from django.core.exceptions import ValidationError

from .models import GeoCity, GeoDistrict, GeoState


def match_geography(state_name="", district_name="", city_name=""):
    state = (
        GeoState.objects.filter(name__iexact=str(state_name).strip()).first()
        if state_name
        else None
    )
    district = None
    city = None
    if state and district_name:
        district = GeoDistrict.objects.filter(
            state=state, name__iexact=str(district_name).strip()
        ).first()
    if state and city_name:
        candidates = list(
            GeoCity.objects.filter(district__state=state, is_active=True)
            .select_related("district")
            .order_by("id")
        )
        matches = [
            item
            for item in candidates
            if item.name.casefold() == str(city_name).strip().casefold()
            or any(
                alias.casefold() == str(city_name).strip().casefold()
                for alias in item.aliases
            )
        ]
        if district:
            matches = [item for item in matches if item.district_id == district.id]
        if len(matches) == 1:
            city = matches[0]
            district = city.district
    if district:
        state = district.state
    return state, district, city


def resolve_geography_ids(state_id=None, district_id=None, city_id=None):
    state = None
    district = None
    city = None
    if state_id not in (None, ""):
        try:
            state = GeoState.objects.get(pk=int(state_id), is_active=True)
        except (ValueError, GeoState.DoesNotExist) as error:
            raise ValidationError({"state_id": "Select an active configured state."}) from error
    if district_id not in (None, ""):
        try:
            district = GeoDistrict.objects.select_related("state").get(
                pk=int(district_id), is_active=True
            )
        except (ValueError, GeoDistrict.DoesNotExist) as error:
            raise ValidationError({"district_id": "Select an active configured district."}) from error
        if state and district.state_id != state.id:
            raise ValidationError({"district_id": "District does not belong to the selected state."})
        state = district.state
    if city_id not in (None, ""):
        try:
            city = GeoCity.objects.select_related("district__state").get(
                pk=int(city_id), is_active=True
            )
        except (ValueError, GeoCity.DoesNotExist) as error:
            raise ValidationError({"city_id": "Select an active configured city."}) from error
        if district and city.district_id != district.id:
            raise ValidationError({"city_id": "City does not belong to the selected district."})
        if state and city.district.state_id != state.id:
            raise ValidationError({"city_id": "City does not belong to the selected state."})
        district = city.district
        state = district.state
    return state, district, city


def resolve_geography_fields(data, branch=None):
    id_keys = ("state_id", "district_id", "city_id")
    has_ids = any(key in data for key in id_keys)
    text_keys = ("state", "district", "city")
    has_text = any(key in data for key in text_keys)
    if has_ids:
        state, district, city = resolve_geography_ids(
            data.get("state_id", branch.state_geo_id if branch else None),
            data.get("district_id", branch.district_geo_id if branch else None),
            data.get("city_id", branch.city_geo_id if branch else None),
        )
    elif branch and not has_text:
        state = branch.state_geo
        district = branch.district_geo
        city = branch.city_geo
    else:
        state_name = data.get("state", branch.state if branch else "")
        district_name = data.get("district", branch.district if branch else "")
        city_name = data.get("city", branch.city if branch else "")
        state, district, city = match_geography(
            state_name, district_name, city_name
        )
    return state, district, city
