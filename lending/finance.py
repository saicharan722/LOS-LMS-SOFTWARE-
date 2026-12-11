"""Post-approval servicing and gross-credit reconciliation inside the locked workspace."""

import calendar
import copy
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from .domain import DomainError, fixture, now, number, profile, ref, require, string
from .models import PaymentOrder

FINANCE_ROLES = ("Finance Manager", "Administrator")
FINANCE_STAGES = ("Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid")
COMMANDS = {
    "record_collection",
    "collection_reminder",
    "collection_followup",
    "close_followup",
    "run_aging_alerts",
    "bank_import",
    "bank_review",
}
ALLOWED = COMMANDS | {
    "disburse",
    "switch_role",
    "profile",
    "read_notices",
    "ticket",
    "reply",
}


def empty_book():
    return {"version": 1, "disbursements": [], "entries": [], "events": []}


def ensure_book(data, demo):
    if "finance" in data:
        return data["finance"]
    book = data["finance"] = empty_book()
    if not demo:
        return book
    # Upgrade only demo workspaces and only missing example entities. Never seed live records.
    seed = fixture(True)
    for key, predicate in [
        (
            "profiles",
            lambda p: (
                p["role"] == "Finance Manager"
                or p["id"] in ("demo-meera", "demo-rohan", "demo-isha")
            ),
        ),
        (
            "applications",
            lambda a: a["owner"] in ("demo-meera", "demo-rohan", "demo-isha"),
        ),
        ("payments", lambda p: p["owner"] in ("demo-meera", "demo-rohan", "demo-isha")),
    ]:
        ids = {x["id"] for x in data[key]}
        data[key].extend(
            copy.deepcopy(p) for p in seed[key] if predicate(p) and p["id"] not in ids
        )
    book.update(copy.deepcopy(seed.get("finance", empty_book())))
    data["payments"].sort(key=lambda p: p["date"], reverse=True)
    return book


def visible_notice(owner, me):
    return (
        owner == me["id"]
        or (owner == "finance" and me["role"] in FINANCE_ROLES)
        or (owner == "staff" and me["role"] not in ("Customer", "Finance Manager"))
    )


def scope_finance(d, me, book):
    if me["role"] not in FINANCE_ROLES:
        d["finance"] = empty_book()
    if me["role"] != "Finance Manager":
        return
    d["applications"] = [a for a in d["applications"] if a["stage"] in FINANCE_STAGES]
    owners = {a["owner"] for a in d["applications"]}
    d["profiles"] = [
        p
        if p["id"] == me["id"]
        else {**profile(p["id"], p["name"], "", p["role"]), "branch": p["branch"]}
        for p in d["profiles"]
        if p["id"] == me["id"] or p["id"] in owners
    ]
    for a in d["applications"]:
        a.update(
            income=0, obligations=0, score=0, employer="", employment="", purpose=""
        )
        a.pop("propertyValue", None)
        a["history"] = [
            {**h, "note": "Lending milestone recorded."}
            for h in a["history"]
            if not h.get("internal") and h["action"] in FINANCE_STAGES
        ]
    d["products"] = []
    d["documents"] = []
    d["tickets"] = [t for t in d["tickets"] if t["owner"] == me["id"]]
    d["audit"] = [
        a
        for a in d["audit"]
        if a["action"]
        in (
            "disburse",
            "pay",
            "Payment captured",
            "record collection",
            "bank import",
            "bank review",
            "collection reminder",
            "collection followup",
        )
    ]


def today():
    return datetime.now(timezone.utc).date().isoformat()


def day_part(s):
    return str(s)[:10]


def past_due(a):
    return (date.fromisoformat(today()) - date.fromisoformat(day_part(a["due"]))).days


def valid_day(s, label, allow_future=False):
    value = string(s, 11)
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise DomainError(f"Enter a valid {label.lower()}.")
    require(
        d.isoformat() == value and value >= "2000-01-01",
        f"Enter a valid {label.lower()}.",
    )
    require(allow_future or value <= today(), f"{label} cannot be in the future.")
    return value


def bank_ref(v):
    r = string(v, 100).upper()
    require(
        re.fullmatch(r"[A-Z0-9][A-Z0-9/_.-]{5,79}", r),
        "Use a bank reference of 6–80 letters, numbers, dashes, dots, or slashes.",
    )
    return r


def available(d, r):
    return not any(
        p.get("bankReference", "").upper() == r for p in d["payments"]
    ) and not any(x["reference"].upper() == r for x in d["finance"]["disbursements"])


def next_due(timestamp):
    d = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    month = d.month % 12 + 1
    year = d.year + int(d.month == 12)
    return d.replace(
        year=year, month=month, day=min(d.day, calendar.monthrange(year, month)[1])
    ).isoformat()


def instalment(a):
    interest = math.floor(a["outstanding"] * a["rate"] / 1200 + 0.5)
    amount = min(a["emi"], a["outstanding"] + interest)
    return {"amount": amount, "principal": amount - interest, "interest": interest}


def notify(d, owner, title, text, page):
    d["notices"].insert(
        0,
        dict(
            id=ref("NT"),
            owner=owner,
            title=title,
            text=text,
            page=page,
            date=now(),
            read=False,
        ),
    )


def post_disbursement(d, a, me, b, demo):
    require(
        me["role"] in ("Branch Manager", "Super Administrator", "System Administrator"),
        "Only an assigned Branch Manager or an explicitly authorized Head Office administrator can disburse.",
        403,
    )
    require(
        a["stage"] == "Accepted",
        "Customer sanction acceptance is required before disbursement.",
    )
    f = ensure_book(d, demo)
    require(
        not any(v["loan"] == a["id"] for v in f["disbursements"]),
        "This loan has already been disbursed.",
        409,
    )
    r = bank_ref(b.get("bankReference") or (ref("DEMO-UTR") if demo else ""))
    require(
        demo or b.get("fundsTransferred") in ("on", True),
        "Confirm that the external transfer has already settled.",
    )
    require(available(d, r), "That bank reference has already been recorded.", 409)
    settled = valid_day(b.get("settledOn") or today(), "Transfer date")
    accept = next(
        (h for h in reversed(a["history"]) if h["action"] == "Accepted"), None
    )
    require(
        settled >= day_part(accept["date"] if accept else a["updated"]),
        "The transfer cannot predate customer acceptance.",
    )
    amt = a["recommended"] or a["amount"]
    require(amt > 0, "The approved amount is missing.")
    rid = ref("DSB")
    first = next_due(settled + "T12:00:00+00:00")
    f["disbursements"].insert(
        0,
        dict(
            id=rid,
            loan=a["id"],
            owner=a["owner"],
            amount=amt,
            reference=r,
            settledOn=settled,
            firstDue=first,
            postedAt=now(),
            actor=me["name"],
            demo=demo,
        ),
    )
    a.update(outstanding=amt, stage="Disbursed", due=first)
    return (
        rid,
        f"{'Demo' if demo else 'Confirmed external'} disbursement {rid}: INR {amt:,.0f}. Bank reference {r}.",
    )


def send_reminder(d, a, actor, automatic=False):
    f = d["finance"]
    past = past_due(a)
    require(
        a["stage"] == "Disbursed" and a["outstanding"] > 0,
        "No instalment is due on this loan.",
    )
    require(past >= -7, "Reminders can be sent from seven days before the due date.")
    prior = [
        e
        for e in f["events"]
        if e["loan"] == a["id"] and e["due"] == a["due"] and e["type"] == "Reminder"
    ]
    if any(day_part(e["date"]) == today() for e in prior):
        return False
    bucket = (
        90
        if past >= 90
        else 30
        if past >= 30
        else 7
        if past >= 7
        else 1
        if past > 0
        else 0
        if past == 0
        else -7
    )
    if automatic and any(
        (
            date.fromisoformat(day_part(e["date"]))
            - date.fromisoformat(day_part(a["due"]))
        ).days
        >= bucket
        for e in prior
    ):
        return False
    when = (
        f"was due on {day_part(a['due'])} and is {past} days overdue"
        if past > 0
        else "is due today"
        if past == 0
        else f"is due on {day_part(a['due'])}"
    )
    text = f"Your {a['product']} instalment of INR {instalment(a)['amount']:,.0f} {when}. Open EMI & payments to review your schedule."
    f["events"].insert(
        0,
        dict(
            id=ref("COL"),
            loan=a["id"],
            due=a["due"],
            type="Reminder",
            date=now(),
            followUpOn="",
            note=text,
            actor=actor,
        ),
    )
    notify(
        d,
        a["owner"],
        "Overdue EMI reminder" if past > 0 else "Upcoming EMI reminder",
        text,
        "EMI & payments",
    )
    return True


def run_alerts(d, actor):
    return sum(
        int(send_reminder(d, a, actor, True))
        for a in d["applications"]
        if a["stage"] == "Disbursed" and a["outstanding"] > 0 and past_due(a) >= -7
    )


def match_entry(e, book, receipts):
    p = next(
        (
            p
            for p in receipts
            if p["id"] == e["receipt"] and p["status"] == "Successful"
        ),
        None,
    )
    if not p:
        return "Unmatched", "No matching receipt reference."
    if any(
        x["id"] != e["id"] and x["status"] == "Matched" and x["receipt"] == p["id"]
        for x in book["entries"]
    ):
        return "Exception", "This receipt is already matched to another bank entry."
    if Decimal(str(e["amount"])) != Decimal(str(p["amount"])):
        return "Exception", "The bank amount differs from the receipt total."
    if e["settledOn"] < day_part(p["date"]):
        return "Exception", "Settlement is earlier than the recorded receipt."
    return "Matched", "Receipt reference, amount, and settlement date verified."


def operate_finance(w, me, action, b):
    require(
        me["role"] in FINANCE_ROLES,
        "This operation requires finance or administrator access.",
        403,
    )
    d = w.data
    book = ensure_book(d, w.demo)
    target = string(b.get("id"), 90)
    message = note = ""
    extra = {}

    def loan():
        a = next((a for a in d["applications"] if a["id"] == target), None)
        require(a, "Loan account not found.", 404)
        return a

    if action == "record_collection":
        a = loan()
        require(
            a["stage"] == "Disbursed" and a["outstanding"] > 0,
            "This loan has no outstanding instalments.",
        )
        require(
            a["due"] == b.get("due"),
            "This instalment was already paid or its schedule changed.",
            409,
        )
        require(
            not PaymentOrder.objects.filter(
                workspace=w, loan=a["id"], due=a["due"], state="created"
            ).exists(),
            "An open hosted checkout must be reconciled before posting another payment.",
            409,
        )
        paid = instalment(a)
        require(paid["principal"] > 0, "The repayment schedule needs review.")
        require(
            number(b.get("amount"), 0.01, 1000000000, "Confirmed amount")
            == paid["amount"],
            "Only the exact current instalment can be posted.",
        )
        require(
            b.get("confirmed") is True,
            "Confirm that you verified the incoming bank credit.",
        )
        r = bank_ref(b.get("bankReference"))
        require(available(d, r), "This bank transfer has already been posted.", 409)
        settled = valid_day(b.get("settledOn"), "Settlement date")
        origin = next(
            (v["settledOn"] for v in book["disbursements"] if v["loan"] == a["id"]),
            day_part(a["date"]),
        )
        latest = max(
            [day_part(p["date"]) for p in d["payments"] if p["app"] == a["id"]]
            or [origin]
        )
        require(
            settled >= max(origin, latest),
            "The credit cannot predate disbursement or the last posted instalment.",
        )
        bank = next((e for e in book["entries"] if e["reference"] == r), None)
        require(
            not bank
            or (
                bank["status"] == "Unmatched"
                and bank["amount"] == paid["amount"]
                and bank["settledOn"] == settled
            ),
            "The existing bank entry is closed or differs from this credit.",
        )
        due = a["due"]
        a["outstanding"] -= paid["principal"]
        a["due"] = next_due(due)
        a["updated"] = now()
        if a["outstanding"] == 0:
            a["stage"] = "Repaid"
        rid = ref("TXN")
        timestamp = now()
        d["payments"].insert(
            0,
            dict(
                id=rid,
                app=a["id"],
                owner=a["owner"],
                product=a["product"],
                **paid,
                date=timestamp if settled == today() else settled + "T12:00:00+00:00",
                postedAt=timestamp,
                balanceAfter=a["outstanding"],
                dueDate=due,
                bankReference=r,
                method="Demo bank transfer" if w.demo else "Bank transfer",
                status="Successful",
            ),
        )
        text = "Bank credit confirmed and posted as " + rid + "."
        h = dict(date=timestamp, action="Matched", actor=me["name"], note=text)
        if bank:
            bank.update(receipt=rid, status="Matched", reason=text)
            bank["history"].append(h)
        else:
            book["entries"].insert(
                0,
                dict(
                    id=ref("BNK"),
                    reference=r,
                    originalReceipt=rid,
                    receipt=rid,
                    amount=paid["amount"],
                    settledOn=settled,
                    status="Matched",
                    reason=text,
                    source="Confirmed bank credit",
                    createdAt=timestamp,
                    history=[h],
                ),
            )
        a["history"].append(
            dict(
                date=timestamp,
                action="EMI received",
                actor=me["name"],
                note=f"Payment {rid} received.",
            )
        )
        notify(
            d,
            a["owner"],
            "Bank payment received",
            f"INR {paid['amount']:,.0f} credited. Receipt {rid} is available.",
            "EMI & payments",
        )
        extra = {"reference": rid}
        note = f"{rid} · {r} · INR {paid['amount']:,.0f} posted to {a['id']}."
        message = "Instalment posted. The customer’s balance and receipt are updated."
    elif action == "collection_reminder":
        a = loan()
        require(
            not b.get("due") or b["due"] == a["due"], "The instalment has changed.", 409
        )
        require(
            send_reminder(d, a, me["name"]),
            "A reminder was already sent for this instalment today.",
            409,
        )
        message = "Reminder delivered to the customer’s notification center."
    elif action == "run_aging_alerts":
        n = run_alerts(d, me["name"])
        message = (
            f"{n} in-app repayment reminders delivered."
            if n
            else "All eligible accounts have already been notified for this milestone."
        )
        target = "Collections"
    elif action == "collection_followup":
        a = loan()
        require(
            a["stage"] == "Disbursed" and a["outstanding"] > 0,
            "Only active accounts can be followed up.",
        )
        follow = valid_day(b.get("followUpOn"), "Follow-up date", True)
        require(
            today()
            <= follow
            <= (date.fromisoformat(today()) + timedelta(days=90)).isoformat(),
            "Choose a follow-up date within the next 90 days.",
        )
        note = string(b.get("note"), 1000)
        require(len(note) >= 5, "Enter a follow-up note of at least five characters.")
        book["events"].insert(
            0,
            dict(
                id=ref("COL"),
                loan=a["id"],
                due=a["due"],
                type="Follow-up",
                date=now(),
                followUpOn=follow,
                note=note,
                actor=me["name"],
            ),
        )
        message = "Internal follow-up scheduled for " + follow + "."
    elif action == "close_followup":
        e = next(
            (
                e
                for e in book["events"]
                if e["id"] == target and e["type"] == "Follow-up"
            ),
            None,
        )
        require(
            e and not e.get("closedAt"),
            "This follow-up is already closed or unavailable.",
        )
        e.update(closedAt=now(), closedBy=me["name"])
        message = "Follow-up marked complete."
    elif action == "bank_import":
        rows = b.get("rows")
        require(
            isinstance(rows, list) and 0 < len(rows) <= 200,
            "Import 1–200 rows at a time.",
        )
        seen = {e["reference"] for e in book["entries"]}
        target = ref("IMP")
        matched = 0
        for row in rows:
            require(isinstance(row, dict), "Invalid bank entry.")
            r = bank_ref(row.get("reference"))
            require(
                r not in seen,
                f"Duplicate bank reference {r}. No rows were imported.",
                409,
            )
            seen.add(r)
            amount = number(row.get("amount"), 0.01, 1000000000, "Bank amount")
            require(
                Decimal(str(amount)).as_tuple().exponent >= -2,
                "Use no more than two decimal places for bank amounts.",
            )
            settled = valid_day(row.get("settledOn"), "Settlement date")
            receipt = string(row.get("receipt"), 80).upper()
            e = dict(
                id=ref("BNK"),
                reference=r,
                originalReceipt=receipt,
                receipt=receipt,
                amount=amount,
                settledOn=settled,
                source=string(b.get("source"), 100) or "Manual entry",
                createdAt=now(),
                history=[],
            )
            e["status"], e["reason"] = match_entry(e, book, d["payments"])
            e["history"].append(
                dict(
                    date=e["createdAt"],
                    action=e["status"],
                    actor=me["name"],
                    note=target + ": " + e["reason"],
                )
            )
            book["entries"].insert(0, e)
            matched += int(e["status"] == "Matched")
        message = f"{len(rows)} bank entries imported; {matched} matched; {len(rows) - matched} need review."
        note = message
    elif action == "bank_review":
        e = next((e for e in book["entries"] if e["id"] == target), None)
        require(e, "Bank entry not found.", 404)
        require(
            e["status"] == b.get("expectedStatus"),
            "This bank entry changed. Reopen it before reviewing.",
            409,
        )
        note = string(b.get("note"), 1000)
        require(len(note) >= 5, "Record a reason for this reconciliation change.")
        op = b.get("operation")
        if op == "match":
            require(
                e["status"] in ("Exception", "Unmatched"),
                "Reopen this record before changing its match.",
            )
            receipt = string(b.get("receipt"), 80).upper()
            status, reason = match_entry({**e, "receipt": receipt}, book, d["payments"])
            require(status == "Matched", reason)
            e.update(receipt=receipt, status=status, reason=reason)
        elif op == "exclude":
            require(
                e["status"] in ("Exception", "Unmatched"),
                "Only unresolved entries can be excluded.",
            )
            e.update(status="Excluded", reason=note)
        elif op == "reopen":
            require(
                e["status"] in ("Matched", "Excluded"),
                "Only closed entries can be reopened.",
            )
            e.update(
                status="Unmatched", receipt="", reason="Reopened for review: " + note
            )
        else:
            raise DomainError("Choose a valid reconciliation action.")
        e["history"].append(
            dict(date=now(), action=e["status"], actor=me["name"], note=note)
        )
        message = f"Bank entry {e['reference']}: {e['status'].lower()}."
    else:
        raise DomainError("Unknown finance operation.")
    return target, note or message, message, extra
