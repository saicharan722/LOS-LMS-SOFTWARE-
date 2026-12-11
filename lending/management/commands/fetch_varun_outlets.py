import csv
import hashlib
import html
import re
from pathlib import Path
from urllib.parse import urljoin

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


DIRECTORY_URL = "https://www.varunmaruti.com/outlets"
CITY_URL = "https://www.varunmaruti.com/Products/getCitiesForOutlets"
LOCATION_URL = "https://www.varunmaruti.com/Products/getLocationsForOutlets"
STATE_NAMES = {"Andhra Pradesh", "Telangana", "Karnataka"}
TYPE_NAMES = {
    "Showroom": "Showroom",
    "Workshop": "Workshop",
    "True Value": "True Value",
    "Driving school": "Driving School",
    "Driving School": "Driving School",
}
CSV_FIELDS = (
    "unique_outlet_id",
    "outlet_code",
    "outlet_name",
    "outlet_type",
    "state",
    "district",
    "city",
    "location",
    "address",
    "pincode",
    "contact_number",
    "email",
    "working_hours",
    "official_page_url",
    "google_maps_url",
    "latitude",
    "longitude",
)


def select_options(document, element_id):
    select_match = re.search(
        rf'<select\b[^>]*\bid=["\']{re.escape(element_id)}["\'][^>]*>(.*?)</select>',
        document,
        re.I | re.S,
    )
    if not select_match:
        raise CommandError(f"Official directory did not return the {element_id} dropdown.")
    options = []
    for value, label in re.findall(
        r'<option\b[^>]*\bvalue=["\']([^"\']*)["\'][^>]*>(.*?)</option>',
        select_match.group(1),
        re.I | re.S,
    ):
        label = html.unescape(re.sub(r"<[^>]*>", "", label)).strip()
        if value and label:
            options.append((value.strip(), label))
    return options


def class_text(markup, class_name):
    match = re.search(
        rf'<[^>]+\bclass=["\'][^"\']*\b{re.escape(class_name)}\b[^"\']*["\'][^>]*>(.*?)</[^>]+>',
        markup,
        re.I | re.S,
    )
    if not match:
        return ""
    text = re.sub(r"<br\s*/?>", " ", match.group(1), flags=re.I)
    text = html.unescape(re.sub(r"<[^>]*>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def record_links(markup):
    return re.findall(
        r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>',
        markup,
        re.I | re.S,
    )


def outlet_cards(document):
    start = document.find('id="outlet_data"')
    if start < 0:
        start = document.find("id='outlet_data'")
    if start < 0:
        return []
    section = document[start:]
    end = section.lower().find("</section>")
    if end >= 0:
        section = section[:end]
    return re.findall(r"<li\b.*?</li>", section, re.I | re.S)


def outlet_details(document):
    detail = {}
    address_match = re.search(
        r'<h3\b[^>]*>\s*Address:\s*</h3>\s*<p\b[^>]*>(.*?)</p>',
        document,
        re.I | re.S,
    )
    if address_match:
        detail["address"] = re.sub(
            r"\s+",
            " ",
            html.unescape(re.sub(r"<[^>]*>", " ", address_match.group(1))),
        ).strip()
    hours_match = re.search(
        r'<li\b[^>]*class=["\']ti["\'][^>]*>\s*Working Hours\s*:\s*([^<]+)',
        document,
        re.I | re.S,
    )
    if hours_match:
        detail["working_hours"] = html.unescape(hours_match.group(1)).strip()
    email_match = re.search(
        r'<a\b[^>]*href=["\']mailto:([^"\']+)["\']',
        document,
        re.I,
    )
    if email_match:
        detail["email"] = html.unescape(email_match.group(1)).strip()
    map_match = re.search(
        r'<iframe\b[^>]*\bsrc=["\']([^"\']*(?:google\.[^"\']*maps|maps\.google\.[^"\']*)[^"\']*)["\']',
        document,
        re.I,
    )
    if map_match:
        detail["google_maps_url"] = html.unescape(map_match.group(1))
    coordinates = re.search(
        r"[?&]q=(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)",
        detail.get("google_maps_url", ""),
    )
    if coordinates:
        detail["latitude"], detail["longitude"] = coordinates.groups()
    return detail


def get_text(session, url, *, data=None):
    response = (
        session.post(url, data=data, timeout=40)
        if data is not None
        else session.get(url, timeout=40)
    )
    response.raise_for_status()
    return response.text


class Command(BaseCommand):
    help = "Export official Varun Motors outlet records to a reviewable CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=str(settings.BASE_DIR / "data" / "varun_outlets.csv"),
            help="CSV output path (default: data/varun_outlets.csv).",
        )

    def handle(self, *args, **options):
        session = requests.Session()
        session.headers.update({"Referer": DIRECTORY_URL})
        page = get_text(session, DIRECTORY_URL)
        state_options = select_options(page, "state_id")
        type_options = select_options(page, "service_type")
        states = {label: value for value, label in state_options if label in STATE_NAMES}
        types = {
            value: TYPE_NAMES[label]
            for value, label in type_options
            if label in TYPE_NAMES
        }
        missing_states = STATE_NAMES - set(states)
        missing_types = set(TYPE_NAMES.values()) - set(types.values())
        if missing_states or missing_types:
            raise CommandError(
                "Official directory dropdown is incomplete. "
                f"Missing states: {sorted(missing_states)}; "
                f"missing outlet types: {sorted(missing_types)}."
            )

        rows = []
        seen_ids = set()
        for state_name, state_id in states.items():
            for type_id, outlet_type in types.items():
                cities = select_options(
                    get_text(
                        session,
                        CITY_URL,
                        data={"state": state_id, "type": type_id},
                    ),
                    "city_id",
                )
                for city_id, city in cities:
                    locations = select_options(
                        get_text(
                            session,
                            LOCATION_URL,
                            data={"city": city_id, "state": state_id, "type": type_id},
                        ),
                        "location_id",
                    )
                    for location_id, location in locations:
                        result_page = get_text(
                            session,
                            DIRECTORY_URL,
                            data={
                                "service_type": type_id,
                                "state_id": state_id,
                                "city_id": city_id,
                                "location_id": location_id,
                                "submit": "Search",
                            },
                        )
                        cards = outlet_cards(result_page)
                        if not cards:
                            continue
                        for card_index, card in enumerate(cards, 1):
                            name = class_text(card, "ndealer-name")
                            address = class_text(card, "ndealer-add")
                            hours = class_text(card, "ntime")
                            official_url = next(
                                (
                                    urljoin(DIRECTORY_URL, link)
                                    for link in record_links(card)
                                    if "/outlet/" in link
                                ),
                                "",
                            )
                            detail = get_text(session, official_url) if official_url else ""
                            detail_fields = outlet_details(detail)
                            postal = re.search(r"\b\d{6}\b", address)
                            external_id = (
                                f"VARUN-{state_id}-{type_id}-{city_id}-{location_id}"
                            )
                            if card_index > 1:
                                suffix = hashlib.sha256(
                                    f"{name}|{address}".encode("utf-8")
                                ).hexdigest()[:10]
                                external_id += f"-{suffix}"
                            if external_id in seen_ids:
                                continue
                            seen_ids.add(external_id)
                            rows.append(
                                {
                                    "unique_outlet_id": external_id,
                                    "outlet_code": "",
                                    "outlet_name": name,
                                    "outlet_type": outlet_type,
                                    "state": state_name,
                                    "district": "",
                                    "city": city,
                                    "location": location,
                                    "address": address,
                                    "pincode": postal.group(0) if postal else "",
                                    "contact_number": detail_fields.get("contact_number", ""),
                                    "email": detail_fields.get("email", ""),
                                    "working_hours": detail_fields.get("working_hours", "") or hours,
                                    "official_page_url": official_url,
                                    "google_maps_url": detail_fields.get("google_maps_url", ""),
                                    "latitude": detail_fields.get("latitude", ""),
                                    "longitude": detail_fields.get("longitude", ""),
                                }
                            )
        if not rows:
            raise CommandError("The official directory returned no outlet records.")

        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        self.stdout.write(
            self.style.SUCCESS(
                f"Exported {len(rows)} outlet records from {len(states)} states "
                f"and {len(types)} outlet types to {output}."
            )
        )
