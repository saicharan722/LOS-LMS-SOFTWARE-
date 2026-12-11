"""The combined LOS/LMS read model and versioned policy governance."""

import copy
from datetime import date, datetime
from django.conf import settings
from django.db import transaction
from ..domain import (
    fixture,
    profile,
    now,
    ref,
    require,
    digest,
    emi,
    number,
    string,
    scope,
)
from ..models import Workspace, AuditEvent
from ..access import authorize, ensure
from ..finance import next_due

APPROVED = {"Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid"}
ACTORS = {
    "Customer": "customer-demo",
    "Loan Officer": "staff-0",
    "Credit Manager": "staff-1",
    "Administrator": "staff-2",
    "Finance Manager": "staff-finance",
}


def enrich_demo():
    d = fixture()
    base = d["applications"][0]
    names = [
        "Priya Menon",
        "Arjun Sethi",
        "Kavya Rao",
        "Aditya Joshi",
        "Riya Kulkarni",
        "Siddharth Verma",
        "Anika Iyer",
        "Kabir Malhotra",
        "Tara Singh",
        "Nikhil Patel",
        "Diya Roy",
        "Rehan Ali",
    ]
    for i, name in enumerate(names):
        pid = f"illustrative-customer-{i}"
        p = profile(pid, name, f"sample{i}@example.test")
        p.update(
            income=125000 + i * 3000,
            kyc="Verified",
            verified=True,
            branch=["Hyderabad", "Guntur", "Bangalore"][i % 3],
            employer="Meridian Services",
            creditScore=745 + i % 45,
        )
        d["profiles"].append(p)
    # A deterministic synthetic portfolio, never seeded into a live institution.
    for i in range(60):
        p = d["profiles"][-12 + i % 12]
        product = d["products"][i % len(d["products"])]
        amount = 300000 + i % 8 * 150000
        term = 48 if i % 3 else 60
        stage = [
            "Disbursed",
            "Disbursed",
            "Credit assessment",
            "Submitted",
            "Approved",
            "Disbursed",
            "Document verification",
            "Awaiting decision",
            "Rejected",
            "Disbursed",
            "Accepted",
            "Sanctioned",
            "Disbursed",
            "KYC verification",
            "Eligibility assessment",
        ][i % 15]
        past = 1 + ((i * 13 + i * i * 3) % 175)
        submitted = now(-past)
        snapshot = {
            **base,
            "id": f"LN-{datetime.now().year}-{2100 + i}",
            "owner": p["id"],
            "product": product["name"],
            "category": product["category"],
            "amount": amount,
            "recommended": amount,
            "tenure": term,
            "rate": product["rate"],
            "fee": product["fee"],
            "emi": emi(amount, product["rate"], term),
            "stage": stage,
            "date": submitted,
            "updated": now(-max(0, past - 3)),
            "due": now(2 + i % 24),
            "income": p["income"],
            "employer": p["employer"],
            "score": p["creditScore"],
            "obligations": 5000 + i % 4 * 1000,
            "propertyValue": 0,
            "vehicleCategory": product.get("productType", ""),
            "downPayment": round(amount * 15 / 100),
            "outstanding": 0,
            "priority": "High" if i % 7 == 0 else "Normal",
            "history": [
                dict(
                    date=submitted,
                    action="Submitted",
                    actor=p["name"],
                    note="Application received.",
                )
            ],
        }
        if stage != "Submitted":
            snapshot["history"].append(
                dict(
                    date=snapshot["updated"],
                    action=stage,
                    actor="Ananya Sharma" if stage not in APPROVED else "Vikram Shah",
                    note="Review milestone recorded.",
                )
            )
        if stage == "Disbursed":
            balance = amount
            steps = max(0, past // 30)
            for j in range(steps):
                interest = round(balance * product["rate"] / 1200)
                principal = snapshot["emi"] - interest
                balance -= principal
                paid = now(-past + 30 * (j + 1))
                d["payments"].append(
                    dict(
                        id=f"TXN-D{i:03d}{j:03d}",
                        app=snapshot["id"],
                        owner=p["id"],
                        product=product["name"],
                        amount=snapshot["emi"],
                        principal=principal,
                        interest=interest,
                        date=paid,
                        method="Auto-debit",
                        status="Successful",
                        balanceAfter=balance,
                    )
                )
            snapshot["outstanding"] = balance
            d["finance"]["disbursements"].append(
                dict(
                    id=f"DSB-P{i:04d}",
                    loan=snapshot["id"],
                    owner=p["id"],
                    amount=amount,
                    reference=f"DEMO-SETTLE-{i:06d}",
                    settledOn=submitted[:10],
                    firstDue=next_due(submitted),
                    postedAt=submitted,
                    actor="Devika Rao",
                    demo=True,
                )
            )
        d["applications"].append(snapshot)
    d["applications"].sort(key=lambda x: x["date"], reverse=True)
    d["payments"].sort(key=lambda x: x["date"], reverse=True)
    d["notices"].append(
        dict(
            id=ref("NT"),
            owner="staff",
            title="Applications ready for review",
            text="Your origination queue includes submitted applications and documents awaiting verification.",
            date=now(),
            read=False,
            page="Applications",
        )
    )
    from ..access import ensure

    return ensure(d, True)


def risk(a, policy):
    income = max(1, a.get("income", 0))
    dti = round((a.get("obligations", 0) + a["emi"]) / income * 100, 1)
    vehicle_value = a.get("vehicleValue") or (
        a["amount"] + a.get("downPayment", 0)
    )
    ltv = round(a["amount"] / vehicle_value * 100, 1) if vehicle_value else None
    eligible = (
        income >= policy["minIncome"]
        and a.get("score", 0) >= policy["minScore"]
        and dti <= policy["maxDti"]
        and (ltv is None or ltv <= policy["maxLtv"])
    )
    capacity = max(0, income * policy["maxDti"] / 100 - a.get("obligations", 0))
    recommendation = min(
        a["amount"],
        round(capacity / max(1, emi(100000, a["rate"], a["tenure"])) * 100000 / 1000)
        * 1000,
    )
    return dict(
        dti=dti,
        ltv=ltv,
        eligible=eligible,
        risk="High"
        if not eligible
        else "Medium"
        if a.get("score", 0) < 750 or dti > 35
        else "Low",
        capacity=round(capacity),
        recommended=recommendation,
    )


def snapshot(w, actor):
    ensure(w.data, w.demo)
    d = scope(w, actor)
    role = d["role"]
    d["permissions"] = (
        {
            r: actions
            for r, actions in {
                "Customer": ["apply", "upload", "accept", "pay", "support"],
                "Loan Officer": ["review", "verify", "assign", "recommend"],
                "Credit Manager": ["assess", "decide", "sanction", "policy-review"],
                "Administrator": [
                    "configure",
                    "authorize",
                    "manage-users",
                    "audit",
                    "disburse",
                ],
                "Finance Manager": ["disburse", "collect", "reconcile", "reports"],
            }.items()
        }
        if role == "Administrator"
        else {}
    )
    d["governance"] = (
        d.get("governance", []) if role in ("Credit Manager", "Administrator") else []
    )
    if role not in ("Administrator", "Loan Officer", "Credit Manager"):
        d.pop("configurationHistory", None)
    if role != "Administrator":
        d.pop("branches", None)
    d["productVersions"] = (
        d.get("productVersions", {}) if role == "Administrator" else {}
    )
    for a in d["applications"]:
        if role != "Finance Manager":
            a["assessment"] = risk(a, d["policy"])
    from ..access import read_scope

    d = read_scope(d, w.data)
    if role == "Sales Officer":
        for application in d["applications"]:
            application.pop("assessment", None)
            application.pop("score", None)
    d["permissions"] = (
        d.get("roleCatalog", {}) if "roles.manage" in d["capabilities"] else {}
    )
    from .mobile import configured as sms_configured
    from ..payments import configured as gateway_configured

    d["smsEnabled"] = sms_configured() and not w.demo
    d["paymentsEnabled"] = gateway_configured() and not w.demo
    d["demoDisbursementPaymentsEnabled"] = bool(
        w.demo and settings.DEMO_ENABLED and settings.DEMO_PAYMENTS_ENABLED
    )
    d["stack"] = {
        "backend": "Django REST Framework",
        "authentication": "JWT",
        "interface": "Bootstrap 5",
        "modules": ["LOS", "LMS"],
    }
    return d


def log(w, me, action, target, note, before):
    w.data["audit"].insert(
        0,
        dict(
            id=ref("AUD"),
            actor=me["name"],
            role=me["role"],
            action=action,
            target=target,
            date=now(),
            detail=note,
        ),
    )
    AuditEvent.objects.create(
        workspace=w,
        actor=me["id"],
        action=action,
        target=target,
        before_hash=before,
        after_hash=digest(w.data),
    )
    w.save(update_fields=["data"])


def effective(w):
    today = date.today().isoformat()
    changed = False
    for g in w.data.get("governance", []):
        if g["state"] != "Scheduled" or g["effectiveOn"] > today:
            continue
        before = digest(w.data)
        target = (
            w.data["policy"]
            if g["kind"] == "Credit policy"
            else next((p for p in w.data["products"] if p["id"] == g["target"]), None)
        )
        if not target or target.get("version") != g["baseVersion"]:
            g["state"] = "Needs revision"
            g["history"].append(
                {
                    "date": now(),
                    "actor": "Effective-date service",
                    "action": "Version conflict",
                    "note": "The underlying configuration changed; a new proposal is required.",
                }
            )
        else:
            old = copy.deepcopy(target)
            target.update(g["proposed"])
            target["version"] = g["baseVersion"] + 1
            g["state"] = "Published"
            g["previous"] = old
            g["publishedAt"] = now()
            g["history"].append(
                {
                    "date": now(),
                    "actor": "Effective-date service",
                    "action": "Published",
                    "note": "Approved terms now apply to new applications.",
                }
            )
        log(
            w,
            {"name": "Effective-date service", "role": "Administrator", "id": "system"},
            "Configuration " + g["state"].lower(),
            g["id"],
            g["reason"],
            before,
        )
        changed = True
    return changed


@transaction.atomic
def governance(wid, actor, op, b, target_id=None):
    w = Workspace.objects.select_for_update().get(pk=wid)
    effective(w)
    me = next(p for p in w.data["profiles"] if p["id"] == actor)
    authorize(w.data, actor, "policy.review")
    before = digest(w.data)
    book = w.data.setdefault("governance", [])
    if op == "propose":
        kind = b.get("kind")
        require(
            kind in ("Product pricing", "Credit policy"), "Choose a valid policy type."
        )
        base = (
            w.data["policy"]
            if kind == "Credit policy"
            else next(
                (x for x in w.data["products"] if x["id"] == b.get("target")), None
            )
        )
        require(base, "Product unavailable.")
        raw = b.get("proposed")
        require(isinstance(raw, dict), "Proposed configuration required.")
        proposed = (
            {
                k: number(raw.get(k, base[k]), lo, hi, k)
                for k, lo, hi in [
                    ("minScore", 300, 900),
                    ("minIncome", 1, 10000000),
                    ("maxDti", 1, 90),
                    ("maxLtv", 1, 100),
                ]
            }
            if kind == "Credit policy"
            else {
                k: number(raw.get(k, base[k]), lo, hi, k)
                for k, lo, hi in [("rate", 0.1, 48), ("fee", 0, 12)]
            }
        )
        require(
            any(proposed[k] != base[k] for k in proposed),
            "Change at least one setting.",
        )
        reason = string(b.get("reason"), 1000)
        require(len(reason) >= 5, "Explain why the change is needed.")
        day = string(b.get("effectiveOn"), 10)
        try:
            when = date.fromisoformat(day)
        except ValueError:
            raise DomainError("Enter a valid effective date.")
        require(when >= date.today(), "The effective date cannot be in the past.")
        g = dict(
            id=ref("CFG"),
            kind=kind,
            target=base.get("id", "POLICY"),
            label=base.get("name", "Credit eligibility policy"),
            baseVersion=base["version"],
            proposed=proposed,
            previous={k: base[k] for k in proposed},
            effectiveOn=day,
            reason=reason,
            state="Awaiting approval",
            maker=actor,
            makerName=me["name"],
            createdAt=now(),
            history=[],
        )
        book.insert(0, g)
        note = "Configuration submitted for independent approval."
    else:
        g = next((g for g in book if g["id"] == target_id), None)
        require(
            g and g["state"] == "Awaiting approval",
            "This proposal is not available for review.",
        )
        require(
            g["maker"] != actor,
            "A different authorized reviewer must approve this change.",
            403,
        )
        require(op in ("approve", "reject"), "Invalid review action.")
        note = string(b.get("note"), 1000)
        require(len(note) >= 4, "A review reason is required.")
        g.update(
            state="Scheduled" if op == "approve" else "Rejected",
            reviewer=actor,
            reviewerName=me["name"],
            reviewedAt=now(),
        )
    g["history"].append(
        dict(date=now(), actor=me["name"], action=g["state"], note=note)
    )
    log(w, me, "Configuration " + g["state"].lower(), g["id"], note, before)
    effective(w)
    return {"data": snapshot(w, actor), "message": note, "reference": g["id"]}


from ..domain import DomainError
