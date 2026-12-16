"""Generate actual PDF and Excel documents from the role-filtered ledger."""

import io
from datetime import date
from xml.sax.saxutils import escape
from django.http import FileResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from ..domain import require
from ..finance import next_due
from .api import Resource


def report_file(title, columns, rows, subtitle, fmt, filename, brand="Lendora"):
    out = io.BytesIO()
    require(fmt in ("pdf", "xlsx"), "Choose PDF or Excel.")
    if fmt == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Lendora report"
        ws.append([title])
        ws.append([subtitle])
        ws.append(columns)
        for row in rows:
            ws.append(row)
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        for c in ws[3]:
            c.font = Font(color="FFFFFF", bold=True)
            c.fill = PatternFill("solid", fgColor="1A335B")
        ws["A1"].font = Font(size=18, bold=True, color="1A335B")
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = ws.dimensions
        for i in range(1, len(columns) + 1):
            ws.column_dimensions[get_column_letter(i)].width = min(
                54,
                max(
                    15,
                    max(
                        len(str(ws.cell(j, i).value or ""))
                        for j in range(3, ws.max_row + 1)
                    )
                    + 3,
                ),
            )
        wb.save(out)
        ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        size = landscape(A4) if len(columns) > 5 else A4
        doc = SimpleDocTemplate(
            out,
            pagesize=size,
            leftMargin=32,
            rightMargin=32,
            topMargin=36,
            bottomMargin=34,
        )
        styles = getSampleStyleSheet()
        label = ParagraphStyle(
            "brand",
            fontName="Helvetica-Bold",
            fontSize=24,
            textColor=colors.HexColor("#20395f"),
            spaceAfter=16,
        )
        txt = ParagraphStyle("cell", fontSize=8, leading=11)
        head = ParagraphStyle(
            "thead", parent=txt, fontName="Helvetica-Bold", textColor=colors.white
        )
        content = [
            Paragraph(escape(brand), label),
            Paragraph(escape(title), styles["Heading2"]),
            Paragraph(escape(subtitle), styles["Normal"]),
            Spacer(1, 18),
        ]
        table = Table(
            [[Paragraph(escape(str(c)), head) for c in columns]]
            + [
                [Paragraph(escape(str(v).replace("₹", "INR ")), txt) for v in r]
                for r in rows
            ],
            repeatRows=1,
            colWidths=[(size[0] - 64) / len(columns)] * len(columns),
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#20395f")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#f1f5fa")],
                    ),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        content.append(table)
        doc.build(content)
        ctype = "application/pdf"
    out.seek(0)
    return FileResponse(
        out, as_attachment=True, filename=filename + "." + fmt, content_type=ctype
    )


class Reports(Resource):
    def get(self, r, kind):
        d = self.state(r)
        require(
            "reports.read" in d["capabilities"],
            "Report export is not permitted for your role.",
            403,
        )
        require(
            kind not in ("applications", "risk")
            or "applications.read" in d["capabilities"],
            "Application reporting is not permitted.",
            403,
        )
        key = r.query_params.get("id", "")
        fmt = r.query_params.get("format_file", "pdf")
        apps = d["applications"]
        payments = d["payments"]
        app = next((x for x in apps if x["id"] == key), None)
        people = {p["id"]: p["name"] for p in d["profiles"]}
        sub = (
            ("SAMPLE WORKSPACE | " if d["demo"] else "")
            + "Generated "
            + date.today().isoformat()
        )
        title = kind.capitalize() + " report"
        cols = ["Reference", "Borrower", "Product", "Requested (INR)", "Stage", "Date"]
        rows = []
        start = r.query_params.get("from", "2000-01-01")
        end = r.query_params.get("to", date.today().isoformat())
        require(start <= end <= date.today().isoformat(), "Invalid report dates.")
        branch = r.query_params.get("branch", "All branches")
        owners = {
            p["id"]
            for p in d["profiles"]
            if branch == "All branches" or p["branch"] == branch
        }
        in_range = lambda s: start <= s[:10] <= end
        if kind in ("applications", "portfolio", "risk"):
            require(
                d["role"] != "Customer" or kind == "applications",
                "Staff report required.",
                403,
            )
            xs = [a for a in apps if a["owner"] in owners and in_range(a["date"])]
            rows = [
                [
                    a["id"],
                    people.get(a["owner"], ""),
                    a["product"],
                    a["amount"],
                    a["stage"],
                    a["date"][:10],
                ]
                for a in xs
            ]
            if kind == "portfolio":
                cols = [
                    "Account",
                    "Product",
                    "Sanctioned (INR)",
                    "Outstanding (INR)",
                    "Monthly EMI",
                    "Next due",
                ]
                rows = [
                    [
                        a["id"],
                        a["product"],
                        a["recommended"] or a["amount"],
                        a["outstanding"],
                        a["emi"],
                        a["due"][:10],
                    ]
                    for a in xs
                    if a["stage"] in ("Disbursed", "Repaid")
                ]
            if kind == "risk":
                require(
                    d["role"] in ("Administrator", "Credit Manager", "Loan Officer"),
                    "Credit access required.",
                    403,
                )
                cols = [
                    "Application",
                    "Credit score",
                    "DTI (%)",
                    "Risk",
                    "Recommended (INR)",
                    "Eligible",
                ]
                rows = [
                    [
                        a["id"],
                        a["score"],
                        a["assessment"]["dti"],
                        a["assessment"]["risk"],
                        a["assessment"]["recommended"],
                        "Yes" if a["assessment"]["eligible"] else "No",
                    ]
                    for a in xs
                ]
        elif kind in ("collections", "statement"):
            if kind == "statement":
                require(app, "Account not found.", 404)
                sub += (
                    " | "
                    + app["id"]
                    + " | Current outstanding INR "
                    + str(app["outstanding"])
                )
            cols = [
                "Receipt",
                "Account",
                "Date",
                "Amount (INR)",
                "Principal",
                "Interest",
            ]
            rows = [
                [
                    p["id"],
                    p["app"],
                    p["date"][:10],
                    p["amount"],
                    p["principal"],
                    p["interest"],
                ]
                for p in payments
                if p["owner"] in owners
                and in_range(p["date"])
                and (kind != "statement" or p["app"] == key)
            ]
        elif kind == "receipt":
            p = next((p for p in payments if p["id"] == key), None)
            require(p, "Receipt not found.", 404)
            title = "Payment receipt"
            cols = ["Detail", "Value"]
            rows = [
                ["Receipt", p["id"]],
                ["Borrower", people.get(p["owner"], "")],
                ["Loan account", p["app"]],
                ["Product", p["product"]],
                ["Date", p["date"][:10]],
                ["Total paid (INR)", p["amount"]],
                ["Principal", p["principal"]],
                ["Interest", p["interest"]],
                ["Method", p["method"]],
                ["Status", p["status"]],
            ]
            if d["demo"]:
                title = "DEMO payment receipt"
                payment_mode = (
                    "RAZORPAY TEST"
                    if str(p.get("method", "")).startswith("Razorpay Test")
                    else "SAMPLE WORKSPACE"
                )
                rows.insert(
                    1,
                    ["Payment mode", payment_mode + " - no real funds moved"],
                )
        elif kind == "sanction":
            require(
                app
                and app["stage"] in ("Sanctioned", "Accepted", "Disbursed", "Repaid"),
                "Sanction letter unavailable.",
                404,
            )
            title = "Loan sanction letter"
            cols = ["Sanction particulars", "Approved terms"]
            rows = [
                ["Application", key],
                ["Borrower", people.get(app["owner"], "")],
                ["Product", app["product"]],
                ["Sanctioned amount (INR)", app["recommended"] or app["amount"]],
                ["Annual rate", str(app["rate"]) + "%"],
                ["Term", str(app["tenure"]) + " months"],
                ["Monthly EMI (INR)", app["emi"]],
                ["Processing fee", str(app.get("fee", 0)) + "%"],
                [
                    "Terms",
                    app.get(
                        "sanctionTerms",
                        "Monthly reducing-balance repayment. Subject to acceptance and signed agreement.",
                    ),
                ],
                [
                    "Acceptance deadline",
                    app.get("sanctionExpires", "Refer to signed agreement"),
                ],
                [
                    "Sanction condition",
                    "This sanction letter is subject to the terms and conditions of the final loan agreement and completion of all applicable verification and documentation requirements. Sanction does not by itself constitute disbursement.",
                ],
            ]
        elif kind == "schedule":
            require(app, "Account not found.", 404)
            title = "Repayment schedule"
            cols = [
                "Instalment",
                "Due date",
                "Principal",
                "Interest",
                "EMI (INR)",
                "Closing balance",
            ]
            balance = (
                app["outstanding"]
                if app["stage"] in ("Disbursed", "Repaid")
                else app["amount"]
            )
            due = app["due"]
            i = 0
            while balance > 0 and i < 480:
                interest = round(balance * app["rate"] / 1200)
                principal = min(balance, max(1, app["emi"] - interest))
                balance -= principal
                i += 1
                rows.append(
                    [i, due[:10], principal, interest, principal + interest, balance]
                )
                due = next_due(due)
        elif kind == "documents":
            cols = ["Document", "Application", "Type", "Status", "Uploaded"]
            rows = [
                [x["name"], x["app"], x["category"], x["status"], x["date"][:10]]
                for x in d["documents"]
                if x["owner"] in owners and in_range(x["date"])
            ]
        elif kind == "audit":
            require(d["role"] == "Administrator", "Administrator required.", 403)
            cols = ["Timestamp", "Actor", "Action", "Reference", "Detail"]
            rows = [
                [a["date"], a["actor"], a["action"], a["target"], a["detail"]]
                for a in d["audit"]
                if in_range(a["date"])
            ]
        else:
            require(False, "Unknown report.", 404)
        return report_file(
            title,
            cols,
            rows,
            sub,
            fmt,
            ("POTLA-" if kind == "sanction" else "Lendora-")
            + kind
            + ("-" + key if key else ""),
            brand="POTLA FINANCE SOLUTIONS" if kind == "sanction" else "Lendora",
        )
