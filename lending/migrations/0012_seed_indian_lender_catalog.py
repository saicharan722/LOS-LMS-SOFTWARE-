from django.db import migrations


CATEGORIES = [
    ("new_car","New Car Loan"),
    ("used_car","Used Car Loan"),
    ("two_wheeler","Two-Wheeler Loan"),
    ("electric_vehicle","Electric Vehicle Loan"),
    ("used_two_wheeler","Used Two-Wheeler Loan"),
    ("commercial_vehicle","Commercial Vehicle Loan"),
    ("light_commercial_vehicle","Light Commercial Vehicle Loan"),
    ("heavy_commercial_vehicle","Heavy Commercial Vehicle Loan"),
    ("taxi_cab","Taxi and Cab Finance"),
    ("fleet","Fleet Finance"),
    ("tractor","Tractor Finance"),
    ("construction_equipment","Construction Equipment Finance"),
    ("loan_against_car","Loan Against Car"),
    ("used_vehicle_refinance","Used Vehicle Refinance"),
    ("balance_transfer","Automobile Loan Balance Transfer"),
]

LENDERS = [
    ("sbi","State Bank of India","bank","public","https://sbi.co.in"),
    ("bob","Bank of Baroda","bank","public","https://www.bankofbaroda.in"),
    ("boi","Bank of India","bank","public","https://www.bankofindia.co.in"),
    ("canara","Canara Bank","bank","public","https://canarabank.bank.in"),
    ("pnb","Punjab National Bank","bank","public","https://www.pnbindia.in"),
    ("uco","UCO Bank","bank","public","https://www.ucobank.com"),
    ("central_bank","Central Bank of India","bank","public","https://www.centralbankofindia.co.in"),
    ("indian_bank","Indian Bank","bank","public","https://www.indianbank.in"),
    ("iob","Indian Overseas Bank","bank","public","https://www.iob.in"),
    ("union_bank","Union Bank of India","bank","public","https://www.unionbankofindia.co.in"),
    ("bom","Bank of Maharashtra","bank","public","https://bankofmaharashtra.in"),
    ("punjab_sind","Punjab and Sind Bank","bank","public","https://punjabandsindbank.co.in"),
    ("hdfc","HDFC Bank","bank","private","https://www.hdfcbank.com"),
    ("icici","ICICI Bank","bank","private","https://www.icicibank.com"),
    ("axis","Axis Bank","bank","private","https://www.axisbank.com"),
    ("idfc_first","IDFC FIRST Bank","bank","private","https://www.idfcfirstbank.com"),
    ("federal","Federal Bank","bank","private","https://www.federalbank.co.in"),
    ("idbi","IDBI Bank","bank","private","https://www.idbibank.in"),
    ("kotak","Kotak Mahindra Bank","bank","private","https://www.kotak.com"),
    ("karnataka","Karnataka Bank","bank","private","https://karnatakabank.com"),
    ("south_indian","South Indian Bank","bank","private","https://www.southindianbank.com"),
    ("indusind","IndusInd Bank","bank","private","https://www.indusind.com"),
    ("yes_bank","Yes Bank","bank","private","https://www.yesbank.in"),
    ("tata_capital","Tata Capital","vehicle_finance","nbfc","https://www.tatacapital.com"),
    ("mahindra_finance","Mahindra Finance","vehicle_finance","nbfc","https://www.mahindrafinance.com"),
    ("shriram_finance","Shriram Finance","vehicle_finance","nbfc","https://www.shriramfinance.in"),
    ("bajaj_finance","Bajaj Finance","nbfc","nbfc","https://www.bajajfinserv.in"),
    ("tvs_credit","TVS Credit","vehicle_finance","nbfc","https://www.tvscredit.com"),
    ("hero_fincorp","Hero FinCorp","nbfc","nbfc","https://www.herofincorp.com"),
    ("cholamandalam","Cholamandalam Investment and Finance Company","vehicle_finance","nbfc","https://www.cholamandalam.com"),
    ("sundaram_finance","Sundaram Finance","vehicle_finance","nbfc","https://www.sundaramfinance.in"),
    ("lt_finance","L&T Finance","vehicle_finance","nbfc","https://www.ltfinance.com"),
    ("muthoot_capital","Muthoot Capital Services","vehicle_finance","nbfc","https://www.muthootcap.com"),
    ("manappuram","Manappuram Finance","nbfc","nbfc","https://www.manappuram.com"),
]


def forwards(apps, schema_editor):
    Workspace = apps.get_model("lending", "Workspace")
    Category = apps.get_model("lending", "LenderProductCategory")
    Institution = apps.get_model("lending", "LenderInstitution")
    Product = apps.get_model("lending", "LenderProduct")
    Rate = apps.get_model("lending", "LenderInterestRate")
    Charge = apps.get_model("lending", "LenderCharge")
    LTV = apps.get_model("lending", "LenderLTVRule")

    categories = {}
    for code, name in CATEGORIES:
        category, _ = Category.objects.update_or_create(code=code, defaults={"name": name, "active": True})
        categories[code] = category

    refs = {
        "sbi": [
            ("new_car", "SBI New Car Loan", "8.40", "9.35", "fixed", "https://sbi.co.in"),
            ("used_car", "SBI Used Car Loan", "10.45", "15.60", "fixed", "https://sbi.co.in"),
            ("two_wheeler", "SBI Two-Wheeler Loan", "11.70", "15.70", "fixed", "https://sbi.co.in"),
        ],
        "icici": [
            ("new_car", "ICICI Bank New Car Loan", "8.00", "11.20", "fixed", "https://www.icicibank.com"),
            ("used_car", "ICICI Bank Used Car Loan", "9.75", "16.50", "fixed", "https://www.icicibank.com"),
        ],
        "axis": [
            ("new_car", "Axis Bank New Car Loan", "8.90", "11.70", "fixed", "https://www.axisbank.com"),
            ("two_wheeler", "Axis Bank Two-Wheeler Loan", "15.00", "25.00", "fixed", "https://www.axisbank.com"),
        ],
        "hdfc": [
            ("new_car", "HDFC Bank New Car Loan", None, None, "fixed", "https://www.hdfcbank.com"),
            ("two_wheeler", "HDFC Bank Two-Wheeler Loan", "14.50", None, "fixed", "https://www.hdfcbank.com"),
        ],
        "bob": [("new_car","Bank of Baroda New Car Loan","7.60","11.35","fixed","https://www.bankofbaroda.in")],
        "boi": [("new_car","Bank of India New Car Loan","7.60","12.55","fixed","https://www.bankofindia.co.in")],
        "canara": [("new_car","Canara Bank New Car Loan","7.45","11.45","fixed","https://canarabank.bank.in")],
        "pnb": [("new_car","PNB New Car Loan","7.60","10.70","fixed","https://www.pnbindia.in")],
        "uco": [("new_car","UCO Bank New Car Loan","7.35","10.00","fixed","https://www.ucobank.com")],
        "central_bank": [("new_car","Central Bank of India New Car Loan","7.50","9.30","fixed","https://www.centralbankofindia.co.in")],
        "indian_bank": [("new_car","Indian Bank New Car Loan","7.50","9.65","fixed","https://www.indianbank.in")],
        "iob": [("new_car","Indian Overseas Bank New Car Loan","7.55","12.00","fixed","https://www.iob.in")],
        "union_bank": [("new_car","Union Bank of India New Car Loan","7.50","10.00","fixed","https://www.unionbankofindia.co.in")],
        "idfc_first": [("new_car","IDFC FIRST Bank New Car Loan","8.99",None,"fixed","https://www.idfcfirstbank.com")],
        "federal": [("new_car","Federal Bank New Car Loan","7.65","9.00","fixed","https://www.federalbank.co.in")],
        "idbi": [("new_car","IDBI Bank New Car Loan","7.75","9.30","fixed","https://www.idbibank.in")],
        "tata_capital": [("new_car","Tata Capital New Car Loan","9.49",None,"fixed","https://www.tatacapital.com")],
        "bajaj_finance": [("two_wheeler","Bajaj Finance Two-Wheeler Loan",None,"24.25","fixed","https://www.bajajfinserv.in")],
        "tvs_credit": [("two_wheeler","TVS Credit Two-Wheeler Loan",None,None,"fixed","https://www.tvscredit.com")],
        "hero_fincorp": [("two_wheeler","Hero FinCorp Two-Wheeler Loan",None,"38.00","fixed","https://www.herofincorp.com")],
        "shriram_finance": [("commercial_vehicle","Shriram Finance Commercial Vehicle Loan","10.00",None,"fixed","https://www.shriramfinance.in")],
    }

    for workspace in Workspace.objects.all().iterator():
        for code, name, institution_type, sector, website in LENDERS:
            lender, _ = Institution.objects.update_or_create(
                workspace=workspace, code=code,
                defaults={
                    "name": name,
                    "institution_type": institution_type,
                    "sector": sector,
                    "website": website,
                    "active": True,
                    "integration_mode": "none",
                },
            )
            for category_code, product_name, minimum, maximum, interest_type, source in refs.get(code, []):
                product, _ = Product.objects.update_or_create(
                    workspace=workspace, lender=lender,
                    category=categories[category_code],
                    code=code + "_" + category_code,
                    defaults={
                        "name": product_name,
                        "published": minimum is not None or maximum is not None,
                        "approval_status": "approved" if minimum is not None or maximum is not None else "pending",
                        "active": True,
                        "minimum_amount": 25000 if category_code == "two_wheeler" else 100000,
                        "maximum_amount": 500000 if category_code == "two_wheeler" else 10000000,
                        "minimum_tenure_months": 6,
                        "maximum_tenure_months": 84,
                        "required_documents": ["PAN","Identity proof","Address proof","Income proof","Vehicle quotation","RC","Insurance"],
                        "verification_source": source,
                        "offer_expiry": None,
                        "last_updated_by": "reference-import",
                    },
                )
                if minimum is not None or maximum is not None:
                    rate, _ = Rate.objects.get_or_create(
                        product=product,
                        defaults={
                            "minimum_rate": minimum,
                            "maximum_rate": maximum,
                            "interest_type": interest_type,
                            "calculation_method": "Reducing balance",
                            "calculation_basis": "Monthly",
                            "date_last_verified": None,
                            "verification_source": source,
                            "source_type": "official_website",
                            "approval_status": "approved",
                            "published": True,
                            "last_updated_by": "reference-import",
                        },
                    )
                    if not rate.published:
                        rate.published = True
                        rate.approval_status = "approved"
                        rate.save(update_fields=["published","approval_status"])
                LTV.objects.update_or_create(
                    product=product,
                    defaults={
                        "maximum_ltv": "90" if category_code in ("new_car","electric_vehicle","two_wheeler") else "85",
                        "active": True,
                    },
                )


class Migration(migrations.Migration):
    dependencies = [("lending", "0011_lendercharge_lenderinterestrate_and_more")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
