"""Role templates are permission ceilings, not client-provided authority."""

from .domain import require

BASE = (
    "Customer",
    "Loan Officer",
    "Credit Manager",
    "Finance Manager",
    "Administrator",
)
EXTRA = (
    "Super Administrator",
    "System Administrator",
    "Branch Manager",
    "Customer Support Executive",
    "Sales Officer",
    "Collection Manager",
)
FDA_ROLE_NAMES = (
    "CFO",
    "Finance Manager",
    "Accounts Manager",
    "Accounts Executive",
    "Accounts Payable Executive",
    "Accounts Receivable Executive",
    "Treasury Manager",
    "Budget Manager",
    "Internal Auditor",
    "Audit Manager",
    "Compliance Officer",
)
DEMO_BRANCH_RENAMES = {
    "Mumbai Central": {
        "name": "Hyderabad",
        "id": "BR-HYD",
        "code": "HYD",
        "address": "Hyderabad, Telangana",
        "state": "Telangana",
        "district": "Hyderabad",
        "city": "Hyderabad",
    },
    "Pune City": {
        "name": "Guntur",
        "id": "BR-GNT",
        "code": "GNT",
        "address": "Guntur, Andhra Pradesh",
        "state": "Andhra Pradesh",
        "district": "Guntur",
        "city": "Guntur",
    },
    "Ahmedabad West": {
        "name": "Bangalore",
        "id": "BR-BLR",
        "code": "BLR",
        "address": "Bangalore, Karnataka",
        "state": "Karnataka",
        "district": "Bangalore",
        "city": "Bangalore",
    },
}
# Fixed authority separation: even a custom officer role cannot approve credit.
CAPS = {
    "Customer": {
        "dashboard.read",
        "applications.read",
        "applications.create",
        "applications.accept",
        "documents.read",
        "documents.upload",
        "accounts.read",
        "payments.read",
        "payments.pay",
        "products.read",
        "support.read",
        "support.reply",
        "profile.write",
        "reports.read",
    },
    "Loan Officer": {
        "dashboard.read",
        "applications.read",
        "applications.review",
        "applications.assign",
        "applications.notes",
        "documents.read",
        "documents.verify",
        "customers.read",
        "accounts.read",
        "payments.read",
        "support.read",
        "support.reply",
        "products.read",
        "profile.write",
        "reports.read",
    },
    "Credit Manager": {
        "dashboard.read",
        "applications.read",
        "applications.decide",
        "applications.sanction",
        "applications.notes",
        "documents.read",
        "documents.verify",
        "customers.read",
        "accounts.read",
        "payments.read",
        "support.read",
        "support.reply",
        "products.read",
        "policy.review",
        "profile.write",
        "reports.read",
    },
    "Finance Manager": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.disbursement.prepare",
        "applications.read",
        "accounts.read",
        "payments.read",
        "finance.post",
        "finance.reconcile",
        "finance.followup",
        "profile.write",
        "support.read",
        "support.reply",
        "reports.read",
        "audit.read",
    },
    "CFO": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.reports.read",
        "audit.read",
    },
    "Accounts Manager": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.reports.read",
        "audit.read",
    },
    "Accounts Executive": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
    },
    "Accounts Payable Executive": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
    },
    "Accounts Receivable Executive": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
    },
    "Treasury Manager": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.reports.read",
        "audit.read",
    },
    "Budget Manager": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.reports.read",
    },
    "Internal Auditor": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "audit.read",
    },
    "Audit Manager": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "finance.reports.read",
        "audit.read",
    },
    "Compliance Officer": {
        "dashboard.read",
        "finance.dashboard.read",
        "finance.records.read",
        "audit.read",
    },
    "Branch Manager": {
        "dashboard.read",
        "disbursement.approve",
        "applications.read",
        "customers.read",
        "accounts.read",
        "payments.read",
        "products.read",
        "support.read",
        "support.reply",
        "profile.write",
        "reports.read",
    },
    "Customer Support Executive": {
        "dashboard.read",
        "support.read",
        "support.reply",
        "profile.write",
    },
    "Sales Officer": {
        "dashboard.read",
        "applications.read",
        "applications.create",
        "applications.notes",
        "documents.read",
        "documents.upload",
        "documents.verify",
        "customers.read",
        "products.read",
        "dealers.read",
        "dealers.manage",
        "sales.manage",
        "profile.write",
        "reports.read",
    },
    "Collection Manager": {
        "dashboard.read",
        "applications.read",
        "accounts.read",
        "payments.read",
        "customers.read",
        "collection.manage",
        "collection.assign",
        "collection.followup",
        "collection.escalate",
        "collection.target",
        "support.read",
        "support.reply",
        "profile.write",
        "reports.read",
        "audit.read",
    },
    "System Administrator": {
        "dashboard.read",
        "applications.read",
        "customers.read",
        "accounts.read",
        "payments.read",
        "products.read",
        "products.configure",
        "users.manage",
        "branches.manage",
        "policy.review",
        "support.read",
        "support.reply",
        "profile.write",
        "audit.read",
        "reports.read",
    },
}
CAPS["Administrator"] = set().union(*CAPS.values()) | {"roles.manage", "system.manage"}
CAPS["Super Administrator"] = CAPS["Administrator"].copy()
ACTION = {
    "apply": "applications.create",
    "process": "applications.review",
    "assign": "applications.assign",
    "note": "applications.notes",
    "decision": "applications.decide",
    "sanction": "applications.sanction",
    "accept": "applications.accept",
    "disburse": "finance.disbursement.prepare",
    "pay": "payments.pay",
    "autopay": "payments.pay",
    "upload": "documents.upload",
    "dealer": "dealers.manage",
    "verify_document": "documents.verify",
    "ticket": "support.reply",
    "reply": "support.reply",
    "product": "products.configure",
    "user": "users.manage",
    "profile": "profile.write",
    "bank_import": "finance.reconcile",
    "bank_review": "finance.reconcile",
    "record_collection": "finance.post",
    "collection_reminder": "finance.followup",
    "collection_followup": "finance.followup",
    "close_followup": "finance.followup",
    "run_aging_alerts": "finance.followup",
    "resubmit": "applications.create",
    "policy": "policy.review",
}


def definition(d, role):
    if role in CAPS:
        return role, CAPS[role]
    c = next((x for x in d.get("roleDefinitions", []) if x["name"] == role), None)
    if not c or c["base"] not in CAPS:
        return "None", set()
    return c["base"], set(c["permissions"]) & CAPS[c["base"]]


def authorize(d, actor, permission):
    me = next((p for p in d["profiles"] if p["id"] == actor), None)
    require(
        me and me["active"] and permission in definition(d, me["role"])[1],
        "Your role does not have permission for this operation.",
        403,
    )
    return me


def template_role(d, me):
    base = definition(d, me["role"])[0]
    return (
        "Administrator"
        if base in ("Super Administrator", "System Administrator")
        else base
    )


def default_branch(data, preferred=""):
    branches = [
        branch["name"]
        for branch in data.get("branches", [])
        if branch.get("name")
        and branch.get("active", True)
        and branch.get("operationalStatus", "Active") == "Active"
    ]
    if preferred in branches:
        return preferred
    if "Hyderabad" in branches:
        return "Hyderabad"
    return branches[0] if len(branches) == 1 else ""


def normalize_demo_branches(data):
    for branch in data.get("branches", []):
        renamed = DEMO_BRANCH_RENAMES.get(branch.get("name"))
        if renamed:
            branch.update(renamed)
    for collection in ("profiles", "applications"):
        for item in data.get(collection, []):
            item["branch"] = DEMO_BRANCH_RENAMES.get(
                item.get("branch"), {}
            ).get("name", item.get("branch", ""))
    policy = data.get("policy", {})
    policy["branch"] = DEMO_BRANCH_RENAMES.get(
        policy.get("branch"), {}
    ).get("name", policy.get("branch", ""))


def ensure(d, demo=False):
    d.setdefault("roleDefinitions", [])
    d.setdefault(
        "branches",
        [
            {
                "id": "BR-HYD",
                "code": "HYD",
                "name": "Hyderabad",
                "department": "Lending operations",
                "address": "Hyderabad, Telangana",
                "state": "Telangana",
                "district": "Hyderabad",
                "city": "Hyderabad",
                "pinCode": "",
                "contactNumber": "",
                "email": "",
                "regionalManager": "",
                "operationalStatus": "Active",
                "active": True,
            },
            {
                "id": "BR-GNT",
                "code": "GNT",
                "name": "Guntur",
                "department": "Lending operations",
                "address": "Guntur, Andhra Pradesh",
                "state": "Andhra Pradesh",
                "district": "Guntur",
                "city": "Guntur",
                "pinCode": "",
                "contactNumber": "",
                "email": "",
                "regionalManager": "",
                "operationalStatus": "Active",
                "active": True,
            },
            {
                "id": "BR-BLR",
                "code": "BLR",
                "name": "Bangalore",
                "department": "Lending operations",
                "address": "Bangalore, Karnataka",
                "state": "Karnataka",
                "district": "Bangalore",
                "city": "Bangalore",
                "pinCode": "",
                "contactNumber": "",
                "email": "",
                "regionalManager": "",
                "operationalStatus": "Active",
                "active": True,
            },
        ],
    )
    if demo:
        normalize_demo_branches(d)
        for i, (role, name) in enumerate(
            zip(
                EXTRA,
                [
                    "Ishaan Verma",
                    "Pooja Shah",
                    "Rahul Kulkarni",
                    "Sneha Joshi",
                    "Aarav Mehta",
                    "Meera Kapoor",
                    "Rohan Nair",
                ],
            )
        ):
            if not any(p["role"] == role for p in d["profiles"]):
                from .domain import profile

                p = profile(
                    "demo-access-" + str(i),
                    name,
                    "demo-access-" + str(i) + "@example.test",
                    role,
                )
                p.update(
                    branch="Hyderabad"
                    if role == "Branch Manager"
                    else "Hyderabad",
                    department="Customer care"
                    if role == "Customer Support Executive"
                    else "Sales"
                    if role == "Sales Officer"
                    else "Lending operations",
                    verified=True,
                )
                d["profiles"].append(p)
        if demo:
            from .domain import profile

            branch_managers = [
                ("demo-bm-guntur", "Guntur Branch Manager", "Guntur"),
                ("demo-bm-bangalore", "Bangalore Branch Manager", "Bangalore"),
            ]
            for manager_id, name, branch_name in branch_managers:
                if not any(
                    p.get("role") == "Branch Manager"
                    and str(p.get("branch", "")).strip() == branch_name
                    for p in d["profiles"]
                ):
                    p = profile(
                        manager_id,
                        name,
                        manager_id + "@example.test",
                        "Branch Manager",
                    )
                    p.update(
                        branch=branch_name,
                        department="Lending operations",
                        verified=True,
                    )
                    d["profiles"].append(p)
    return d


def read_scope(d, stored):
    me = d["me"]
    base, perms = definition(stored, me["role"])
    role = template_role(stored, me)
    d["baseRole"] = role
    d["displayRole"] = me["role"]
    d["capabilities"] = sorted(perms)
    admin = "users.manage" in perms
    # Expose the switcher only inside private demo institutions.
    d["workspaceRoles"] = list(BASE) + list(EXTRA) if d["demo"] else [me["role"]]
    if d["demo"]:
        d["workspaceRoles"] += [
            r["name"]
            for r in stored.get("roleDefinitions", [])
            if any(p["role"] == r["name"] and p["active"] for p in stored["profiles"])
        ]
        d["workspaceRoles"] = [
            role
            for role in d["workspaceRoles"]
            if role not in ("Super Administrator", "System Administrator")
        ]
    d["allowedRoles"] = (
        (
            list(BASE)
            + list(EXTRA)
            + [r["name"] for r in stored.get("roleDefinitions", [])]
        )
        if admin
        else []
    )
    if me["role"] == "System Administrator":
        d["allowedRoles"] = [
            r
            for r in d["allowedRoles"]
            if r not in ("Administrator", "Super Administrator", "System Administrator")
            and "roles.manage" not in definition(stored, r)[1]
        ]
    d["roleCatalog"] = (
        {k: sorted(v) for k, v in CAPS.items()} if "roles.manage" in perms else {}
    )
    d["roleDefinitions"] = (
        stored.get("roleDefinitions", []) if "roles.manage" in perms else []
    )
    d["role"] = role
    if role == "Branch Manager":
        owners = {
            p["id"]
            for p in stored["profiles"]
            if p["role"] == "Customer" and p["branch"] == me["branch"]
        }
        d["applications"] = [a for a in d["applications"] if a["owner"] in owners]
        d["payments"] = [p for p in d["payments"] if p["owner"] in owners]
        d["tickets"] = [
            t for t in d["tickets"] if t["owner"] in owners or t["owner"] == me["id"]
        ]
        d["profiles"] = [
            p for p in d["profiles"] if p["id"] in owners or p["id"] == me["id"]
        ]
    if role == "Customer Support Executive":
        owners = {t["owner"] for t in d["tickets"]} | {me["id"]}
        d["profiles"] = [
            p
            if p["id"] == me["id"]
            else {k: p.get(k, "") for k in ["id", "name", "role", "branch"]}
            for p in d["profiles"]
            if p["id"] in owners
        ]
        d["applications"] = []
        d["documents"] = []
        d["payments"] = []
    if role == "Sales Officer":
        # Sales Officers may track every customer application in the workspace,
        # but they cannot change applications they did not originate.
        app_ids = {a["id"] for a in d["applications"]}
        customer_ids = {a["owner"] for a in d["applications"]}
        for application in d["applications"]:
            application["history"] = [
                event for event in application.get("history", [])
                if not event.get("internal")
            ]
            application.pop("assessment", None)
            application.pop("score", None)
        d["documents"] = [
            doc for doc in d["documents"] if doc.get("app") in app_ids
        ]
        d["profiles"] = [
            p for p in d["profiles"] if p["id"] == me["id"] or p["id"] in customer_ids
        ]
        d["payments"] = []
        d["tickets"] = []
    for key, perm in [
        ("applications", "applications.read"),
        ("documents", "documents.read"),
        ("payments", "payments.read"),
        ("products", "products.read"),
        ("tickets", "support.read"),
        ("audit", "audit.read"),
    ]:
        if perm not in perms:
            d[key] = []
    if (
        "customers.read" not in perms
        and not admin
        and role not in ("Finance Manager", "Customer Support Executive")
    ):
        d["profiles"] = [me]
    if not ({"finance.post", "finance.reconcile", "finance.followup"} & perms):
        d["finance"] = {"version": 1, "events": [], "entries": [], "disbursements": []}
    if "branches.manage" not in perms:
        d.pop("branches", None)
    if "policy.review" not in perms:
        d["governance"] = []
    if role == "Sales Officer":
        d["notices"] = [n for n in d["notices"] if n["owner"] == me["id"]]
    if (
        role in ("Customer Support Executive", "Branch Manager")
        or me["role"] not in CAPS
    ):
        d["notices"] = [n for n in d["notices"] if n["owner"] == me["id"]]
    return d
