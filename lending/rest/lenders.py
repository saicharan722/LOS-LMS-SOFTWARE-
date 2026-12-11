from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib

from django.db import transaction
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import PermissionDenied

from .. import access
from ..models import (
    Workspace,
    LenderInstitution,
    LenderBranch,
    LenderProduct,
    LenderDownPaymentRule,
    LenderLTVRule,
    LenderOfferApproval,
    LenderOfferPublication,
    LenderProductCategory,
    LenderInterestRate,
    LenderCharge,
    LenderLTVRule,
    LenderEligibilityRule,
    LenderOfferSearch,
    CustomerOfferComparison,
    SelectedLenderOffer,
    CustomerApplicationConsent,
    LenderApplicationRouting,
    LenderAPIRequestLog,
)


def dec(value, default="0"):
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            return Decimal(default)
        return result
    except Exception:
        return Decimal(default)


def money_round(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def seed_lender_catalog(workspace):
    categories = [
        ("new_car","New Car Loan"),("used_car","Used Car Loan"),("two_wheeler","Two-Wheeler Loan"),
        ("electric_vehicle","Electric Vehicle Loan"),("used_two_wheeler","Used Two-Wheeler Loan"),
        ("commercial_vehicle","Commercial Vehicle Loan"),("light_commercial_vehicle","Light Commercial Vehicle Loan"),
        ("heavy_commercial_vehicle","Heavy Commercial Vehicle Loan"),("taxi_cab","Taxi and Cab Finance"),
        ("fleet","Fleet Finance"),("tractor","Tractor Finance"),("construction_equipment","Construction Equipment Finance"),
        ("loan_against_car","Loan Against Car"),("used_vehicle_refinance","Used Vehicle Refinance"),
        ("balance_transfer","Automobile Loan Balance Transfer"),
    ]
    category_map = {}
    for code, name in categories:
        category, _ = LenderProductCategory.objects.get_or_create(code=code, defaults={"name": name, "active": True})
        category_map[code] = category

    lenders = [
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
    refs = {
        "sbi":[("new_car","SBI New Car Loan","8.40","9.35"),("used_car","SBI Used Car Loan","10.45","15.60"),("two_wheeler","SBI Two-Wheeler Loan","11.70","15.70")],
        "icici":[("new_car","ICICI Bank New Car Loan","8.00","11.20"),("used_car","ICICI Bank Used Car Loan","9.75","16.50")],
        "axis":[("new_car","Axis Bank New Car Loan","8.90","11.70"),("two_wheeler","Axis Bank Two-Wheeler Loan","15.00","25.00")],
        "hdfc":[("new_car","HDFC Bank New Car Loan",None,None),("two_wheeler","HDFC Bank Two-Wheeler Loan","14.50",None)],
        "bob":[("new_car","Bank of Baroda New Car Loan","7.60","11.35")],
        "boi":[("new_car","Bank of India New Car Loan","7.60","12.55")],
        "canara":[("new_car","Canara Bank New Car Loan","7.45","11.45")],
        "pnb":[("new_car","PNB New Car Loan","7.60","10.70")],
        "uco":[("new_car","UCO Bank New Car Loan","7.35","10.00")],
        "central_bank":[("new_car","Central Bank of India New Car Loan","7.50","9.30")],
        "indian_bank":[("new_car","Indian Bank New Car Loan","7.50","9.65")],
        "iob":[("new_car","Indian Overseas Bank New Car Loan","7.55","12.00")],
        "union_bank":[("new_car","Union Bank of India New Car Loan","7.50","10.00")],
        "idfc_first":[("new_car","IDFC FIRST Bank New Car Loan","8.99",None)],
        "federal":[("new_car","Federal Bank New Car Loan","7.65","9.00")],
        "idbi":[("new_car","IDBI Bank New Car Loan","7.75","9.30")],
        "tata_capital":[("new_car","Tata Capital New Car Loan","9.49",None)],
        "bajaj_finance":[("two_wheeler","Bajaj Finance Two-Wheeler Loan",None,"24.25")],
        "tvs_credit":[("two_wheeler","TVS Credit Two-Wheeler Loan",None,None)],
        "hero_fincorp":[("two_wheeler","Hero FinCorp Two-Wheeler Loan",None,"38.00")],
        "shriram_finance":[("commercial_vehicle","Shriram Finance Commercial Vehicle Loan","10.00",None)],
    }
    for code, name, institution_type, sector, website in lenders:
        lender, _ = LenderInstitution.objects.update_or_create(
            workspace=workspace, code=code,
            defaults={"name":name,"institution_type":institution_type,"sector":sector,"website":website,"active":True,"integration_mode":"none"},
        )
        for category_code, product_name, minimum, maximum in refs.get(code, []):
            product, _ = LenderProduct.objects.update_or_create(
                workspace=workspace, lender=lender, category=category_map[category_code],
                code=code+"_"+category_code,
                defaults={
                    "name":product_name,
                    "published":minimum is not None or maximum is not None,
                    "approval_status":"approved" if minimum is not None or maximum is not None else "pending",
                    "active":True,
                    "minimum_amount":Decimal("25000") if category_code=="two_wheeler" else Decimal("100000"),
                    "maximum_amount":Decimal("500000") if category_code=="two_wheeler" else Decimal("10000000"),
                    "minimum_tenure_months":6,"maximum_tenure_months":84,
                    "required_documents":["PAN","Identity proof","Address proof","Income proof","Vehicle quotation","RC","Insurance"],
                    "verification_source":website,"last_updated_by":"reference-import",
                },
            )
            if minimum is not None or maximum is not None:
                rate, _ = LenderInterestRate.objects.get_or_create(
                    product=product,
                    defaults={
                        "minimum_rate":dec(minimum) if minimum else None,
                        "maximum_rate":dec(maximum) if maximum else None,
                        "quoted_rate":dec(minimum) if minimum else dec(maximum) if maximum else None,
                        "interest_type":"fixed","calculation_method":"Reducing balance","calculation_basis":"Monthly",
                        "verification_source":website,"source_type":"official_website",
                        "approval_status":"approved","published":True,"last_updated_by":"reference-import",
                    },
                )
                if not rate.published:
                    rate.published=True
                    rate.approval_status="approved"
                    rate.save(update_fields=["published","approval_status"])
            LenderLTVRule.objects.update_or_create(
                product=product, defaults={"maximum_ltv":Decimal("90") if category_code in ("new_car","electric_vehicle","two_wheeler") else Decimal("85"),"active":True}
            )


def emi(principal, annual_rate, tenure):
    principal = dec(principal)
    annual_rate = dec(annual_rate)
    tenure = int(tenure)
    if principal <= 0 or tenure <= 0:
        return Decimal("0")
    monthly = annual_rate / Decimal("1200")
    if monthly == 0:
        return money_round(principal / tenure)
    factor = (Decimal("1") + monthly) ** tenure
    return money_round(principal * monthly * factor / (factor - Decimal("1")))


def workspace(request):
    wid, _actor = request.lending_identity
    return Workspace.objects.get(pk=wid)


class LenderResource(APIView):
    def get_workspace(self, request):
        wid, _actor = request.lending_identity
        return Workspace.objects.get(pk=wid)

    def authorize_admin(self, request):
        w = workspace(request)
        wid, actor = request.lending_identity
        return w, access.authorize(w.data, actor, "products.configure")


class Lenders(LenderResource):
    def get(self, request, lender_id=None):
        w = workspace(request)
        qs = LenderInstitution.objects.filter(workspace=w, active=True).order_by("name")
        if lender_id:
            lender = qs.filter(pk=lender_id).first()
            if not lender:
                return Response({"error": "Lender not found."}, status=404)
            products = lender.products.filter(active=True, published=True).select_related("category")
            return Response({
                "id": lender.id,
                "name": lender.name,
                "institution_type": lender.institution_type,
                "sector": lender.sector,
                "logo": lender.logo,
                "website": lender.website,
                "integration_mode": lender.integration_mode,
                "products": [{"id": p.id, "code": p.code, "name": p.name, "category": p.category.name} for p in products],
            })
        return Response({"count": qs.count(), "results": [
            {"id": l.id, "name": l.name, "institution_type": l.institution_type, "sector": l.sector,
             "logo": l.logo, "website": l.website, "active": l.active}
            for l in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w, me = self.authorize_admin(request)
        b = request.data
        lender = LenderInstitution.objects.create(
            workspace=w,
            code=str(b.get("code", "")).strip(),
            name=str(b.get("name", "")).strip(),
            institution_type=str(b.get("institution_type", "bank")),
            sector=str(b.get("sector", "private")),
            logo=str(b.get("logo", "")).strip(),
            website=str(b.get("website", "")).strip(),
            active=bool(b.get("active", True)),
            integration_mode=str(b.get("integration_mode", "none")),
        )
        return Response({"id": lender.id, "name": lender.name}, status=201)


class LenderProducts(LenderResource):
    def get(self, request):
        w = workspace(request)
        qs = LenderProduct.objects.filter(workspace=w, active=True, published=True).select_related("lender","category").order_by("lender__name","name")
        return Response({"count": qs.count(), "results": [
            {"id": p.id, "lender_id": p.lender_id, "lender": p.lender.name,
             "category": p.category.code, "category_name": p.category.name,
             "name": p.name, "verification_source": p.verification_source,
             "offer_expiry": p.offer_expiry.isoformat() if p.offer_expiry else None}
            for p in qs
        ]})


class AutoLoanTypes(LenderResource):
    def get(self, request):
        qs = LenderProductCategory.objects.filter(active=True).order_by("name")
        return Response({"count": qs.count(), "results": [
            {"code": c.code, "name": c.name} for c in qs
        ]})


class OfferSearch(LenderResource):
    def _published_rate(self, product):
        return product.rates.filter(published=True, approval_status="approved").order_by("-created_at").first()

    def _ltv(self, product):
        rule = product.ltv_rules.filter(active=True).order_by("-maximum_ltv").first()
        return rule.maximum_ltv if rule else Decimal("85")

    def _charges(self, product):
        today = date.today()
        charges = []
        for charge in product.charges.filter(active=True).order_by("name"):
            if charge.effective_date and charge.effective_date > today:
                continue
            if charge.expiry_date and charge.expiry_date < today:
                continue
            amount = dec(charge.amount)
            if charge.charge_type == "percentage":
                amount = dec(charge.percentage)
            charges.append({
                "code": charge.code,
                "name": charge.name,
                "type": charge.charge_type,
                "amount": str(charge.amount) if charge.amount is not None else None,
                "percentage": str(charge.percentage) if charge.percentage is not None else None,
                "minimum_amount": str(charge.minimum_amount) if charge.minimum_amount is not None else None,
                "maximum_amount": str(charge.maximum_amount) if charge.maximum_amount is not None else None,
                "gst_applicable": charge.gst_applicable,
                "payment_timing": charge.payment_timing,
            })
        return charges

    def post(self, request):
        w = workspace(request)
        wid, actor = request.lending_identity
        b = request.data
        category_code = str(b.get("category") or b.get("product_type") or "").strip()
        vehicle_cost = dec(b.get("vehicle_cost"))
        requested_amount = dec(b.get("loan_amount"))
        tenure = int(b.get("tenure_months", 60))
        sort_by = str(b.get("sort_by", "lowest_interest"))
        if vehicle_cost <= 0:
            return Response({"error": "Vehicle cost must be greater than zero."}, status=400)

        search = LenderOfferSearch.objects.create(
            workspace=w, owner=actor, category_code=category_code,
            vehicle_cost=vehicle_cost,
            loan_amount=requested_amount if requested_amount > 0 else vehicle_cost,
            tenure_months=tenure,
            monthly_income=dec(b.get("monthly_income")),
            sort_by=sort_by,
        )
        qs = LenderProduct.objects.filter(
            workspace=w, active=True, published=True, approval_status="approved",
            category__code=category_code,
        ).select_related("lender","category").prefetch_related("rates","ltv_rules","charges")

        results = []
        for product in qs:
            rate = self._published_rate(product)
            if not rate:
                continue
            ltv = self._ltv(product)
            eligible_vehicle_value = vehicle_cost
            max_funding = money_round(eligible_vehicle_value * ltv / Decimal("100"))
            approved_amount = requested_amount if requested_amount > 0 else max_funding
            approved_amount = min(approved_amount, max_funding)
            if product.maximum_amount:
                approved_amount = min(approved_amount, product.maximum_amount)
            approved_amount = max(Decimal("0"), approved_amount)
            down_payment = money_round(max(Decimal("0"), vehicle_cost - approved_amount))
            minimum_rate = rate.minimum_rate
            maximum_rate = rate.maximum_rate
            quoted_rate = rate.quoted_rate or minimum_rate or maximum_rate
            if quoted_rate is None:
                continue
            monthly_emi = emi(approved_amount, quoted_rate, tenure)
            total_repayment = money_round(monthly_emi * tenure)
            total_interest = money_round(max(Decimal("0"), total_repayment - approved_amount))
            charges = self._charges(product)
            upfront = Decimal("0")
            for charge in charges:
                if charge["payment_timing"] not in ("upfront","separate"):
                    continue
                if charge["type"] == "percentage":
                    pct = dec(charge["percentage"])
                    value = approved_amount * pct / Decimal("100")
                else:
                    value = dec(charge["amount"])
                minimum = dec(charge["minimum_amount"]) if charge["minimum_amount"] else Decimal("0")
                maximum = dec(charge["maximum_amount"]) if charge["maximum_amount"] else None
                value = max(value, minimum)
                if maximum is not None:
                    value = min(value, maximum)
                if charge["gst_applicable"]:
                    value *= Decimal("1.18")
                upfront += money_round(value)
            results.append({
                "id": product.id,
                "lender_id": product.lender_id,
                "lender": product.lender.name,
                "logo": product.lender.logo,
                "loan_product": product.name,
                "category": product.category.name,
                "interest_type": rate.interest_type,
                "minimum_rate": str(minimum_rate) if minimum_rate is not None else None,
                "maximum_rate": str(maximum_rate) if maximum_rate is not None else None,
                "actual_quoted_rate": str(quoted_rate),
                "ltv": str(ltv),
                "maximum_eligible_funding": str(max_funding),
                "down_payment": str(down_payment),
                "vehicle_cost": str(money_round(vehicle_cost)),
                "loan_amount": str(money_round(approved_amount)),
                "tenure_months": tenure,
                "emi": str(monthly_emi),
                "total_interest": str(total_interest),
                "total_repayment": str(total_repayment),
                "upfront_charges": str(money_round(upfront)),
                "total_upfront_requirement": str(money_round(down_payment + upfront)),
                "charges": charges,
                "required_documents": product.required_documents,
                "verification_date": rate.date_last_verified.isoformat() if rate.date_last_verified else None,
                "source": rate.verification_source or product.verification_source or "Contact lender / quotation required",
                "offer_expiry": product.offer_expiry.isoformat() if product.offer_expiry else None,
            })

        if sort_by == "lowest_emi":
            results.sort(key=lambda x: dec(x["emi"]))
        elif sort_by == "lowest_upfront":
            results.sort(key=lambda x: dec(x["total_upfront_requirement"]))
        elif sort_by == "lowest_down_payment":
            results.sort(key=lambda x: dec(x["down_payment"]))
        elif sort_by == "highest_funding":
            results.sort(key=lambda x: dec(x["maximum_eligible_funding"]), reverse=True)
        else:
            results.sort(key=lambda x: dec(x["actual_quoted_rate"]))

        return Response({"search_id": search.id, "count": len(results), "results": results})


class OfferDetail(LenderResource):
    def get(self, request, offer_id):
        w = workspace(request)
        product = LenderProduct.objects.filter(workspace=w, pk=offer_id, active=True, published=True).select_related("lender","category").first()
        if not product:
            return Response({"error": "Offer not found."}, status=404)
        rate = product.rates.filter(published=True, approval_status="approved").order_by("-created_at").first()
        ltv = product.ltv_rules.filter(active=True).order_by("-maximum_ltv").first()
        return Response({
            "id": product.id,
            "lender": product.lender.name,
            "loan_product": product.name,
            "category": product.category.name,
            "minimum_rate": str(rate.minimum_rate) if rate and rate.minimum_rate is not None else None,
            "maximum_rate": str(rate.maximum_rate) if rate and rate.maximum_rate is not None else None,
            "interest_type": rate.interest_type if rate else None,
            "ltv": str(ltv.maximum_ltv) if ltv else None,
            "source": rate.verification_source if rate and rate.verification_source else "Contact lender / quotation required",
        })


class OfferCompare(LenderResource):
    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        wid, actor = request.lending_identity
        offer_ids = request.data.get("offer_ids", [])
        if not isinstance(offer_ids, list) or not 1 <= len(offer_ids) <= 4:
            return Response({"error": "Select between 1 and 4 offers."}, status=400)
        search = LenderOfferSearch.objects.create(
            workspace=w, owner=actor, category_code=str(request.data.get("category","")),
            vehicle_cost=dec(request.data.get("vehicle_cost")),
            loan_amount=dec(request.data.get("loan_amount")),
            tenure_months=int(request.data.get("tenure_months",60)),
            monthly_income=dec(request.data.get("monthly_income")),
        )
        comparison = CustomerOfferComparison.objects.create(search=search, offer_ids=offer_ids)
        return Response({"id": comparison.id, "offer_ids": offer_ids})


class EMICalculate(LenderResource):
    def post(self, request):
        principal = dec(request.data.get("principal"))
        rate = dec(request.data.get("annual_rate"))
        tenure = int(request.data.get("tenure_months", 0))
        monthly = emi(principal, rate, tenure)
        total = money_round(monthly * tenure)
        return Response({
            "emi": str(monthly),
            "total_interest": str(money_round(total - principal)),
            "total_repayment": str(total),
        })


class DownPaymentCalculate(LenderResource):
    def post(self, request):
        vehicle_cost = dec(request.data.get("vehicle_cost"))
        ltv = dec(request.data.get("ltv"))
        loan_amount = dec(request.data.get("loan_amount"))
        if ltv <= 0:
            ltv = Decimal("85")
        eligible = money_round(vehicle_cost * ltv / Decimal("100"))
        approved = min(loan_amount if loan_amount > 0 else eligible, eligible)
        down_payment = money_round(max(Decimal("0"), vehicle_cost - approved))
        return Response({
            "vehicle_cost": str(money_round(vehicle_cost)),
            "maximum_eligible_funding": str(eligible),
            "approved_loan_amount": str(money_round(approved)),
            "down_payment": str(down_payment),
        })


class ChargesCalculate(LenderResource):
    def post(self, request):
        w = workspace(request)
        product_id = request.data.get("product_id")
        loan_amount = dec(request.data.get("loan_amount"))
        product = LenderProduct.objects.filter(workspace=w, pk=product_id).first()
        if not product:
            return Response({"error": "Lender product not found."}, status=404)
        total = Decimal("0")
        breakdown = []
        for charge in product.charges.filter(active=True):
            amount = dec(charge.amount)
            if charge.charge_type == "percentage":
                amount = loan_amount * dec(charge.percentage) / Decimal("100")
            amount = max(amount, dec(charge.minimum_amount))
            if charge.maximum_amount:
                amount = min(amount, dec(charge.maximum_amount))
            if charge.gst_applicable:
                amount *= Decimal("1.18")
            amount = money_round(amount)
            total += amount
            breakdown.append({"code": charge.code, "name": charge.name, "amount": str(amount), "gst_applicable": charge.gst_applicable})
        return Response({"charges": breakdown, "total_charges": str(money_round(total))})


class AdminLenderProduct(LenderResource):
    @transaction.atomic
    def post(self, request, lender_id=None):
        w, me = self.authorize_admin(request)
        lender = LenderInstitution.objects.filter(workspace=w, pk=lender_id).first()
        if not lender:
            return Response({"error": "Lender not found."}, status=404)
        category, _ = LenderProductCategory.objects.get_or_create(
            code=str(request.data.get("category","")),
            defaults={"name": str(request.data.get("category_name") or request.data.get("category","")).replace("_"," ").title()},
        )
        product = LenderProduct.objects.create(
            workspace=w, lender=lender, category=category,
            code=str(request.data.get("code","")).strip(),
            name=str(request.data.get("name","")).strip(),
            published=False,
            approval_status="pending",
            minimum_amount=(dec(request.data.get("minimum_amount")) if request.data.get("minimum_amount") not in (None,"") else None),
            maximum_amount=(dec(request.data.get("maximum_amount")) if request.data.get("maximum_amount") not in (None,"") else None),
            minimum_tenure_months=int(request.data.get("minimum_tenure_months",6)),
            maximum_tenure_months=int(request.data.get("maximum_tenure_months",84)),
            required_documents=request.data.get("required_documents",[]),
            eligibility_criteria=request.data.get("eligibility_criteria",{}),
            verification_source=str(request.data.get("verification_source","")).strip(),
            last_updated_by=str(me.get("name","Administrator")),
        )
        return Response({"id": product.id, "approval_status": product.approval_status}, status=201)


class AdminLenderRate(LenderResource):
    @transaction.atomic
    def post(self, request):
        w, me = self.authorize_admin(request)
        product = LenderProduct.objects.filter(workspace=w, pk=request.data.get("product_id")).first()
        if not product:
            return Response({"error": "Lender product not found."}, status=404)
        minimum = dec(request.data.get("minimum_rate")) if request.data.get("minimum_rate") not in (None,"") else None
        maximum = dec(request.data.get("maximum_rate")) if request.data.get("maximum_rate") not in (None,"") else None
        quoted = dec(request.data.get("quoted_rate")) if request.data.get("quoted_rate") not in (None,"") else None
        rate = LenderInterestRate.objects.create(
            product=product,
            minimum_rate=minimum,
            maximum_rate=maximum,
            quoted_rate=quoted,
            interest_type=str(request.data.get("interest_type","fixed")),
            calculation_method=str(request.data.get("calculation_method","Reducing balance")),
            calculation_basis=str(request.data.get("calculation_basis","Monthly")),
            effective_date=request.data.get("effective_date") or None,
            expiry_date=request.data.get("expiry_date") or None,
            date_last_verified=request.data.get("date_last_verified") or None,
            verification_source=str(request.data.get("verification_source","")).strip(),
            source_document=str(request.data.get("source_document","")).strip(),
            source_type=str(request.data.get("source_type","pending_admin")),
            approval_status="pending",
            published=False,
            last_updated_by=str(me.get("name","Administrator")),
        )
        return Response({"id": rate.id, "approval_status": rate.approval_status}, status=201)


class AdminLenderCharge(LenderResource):
    @transaction.atomic
    def post(self, request):
        w, me = self.authorize_admin(request)
        product = LenderProduct.objects.filter(workspace=w, pk=request.data.get("product_id")).first()
        if not product:
            return Response({"error": "Lender product not found."}, status=404)
        charge = LenderCharge.objects.create(
            product=product,
            code=str(request.data.get("code","")).strip(),
            name=str(request.data.get("name","")).strip(),
            charge_type=str(request.data.get("charge_type","fixed")),
            amount=dec(request.data.get("amount")) if request.data.get("amount") not in (None,"") else None,
            percentage=dec(request.data.get("percentage")) if request.data.get("percentage") not in (None,"") else None,
            minimum_amount=dec(request.data.get("minimum_amount")) if request.data.get("minimum_amount") not in (None,"") else None,
            maximum_amount=dec(request.data.get("maximum_amount")) if request.data.get("maximum_amount") not in (None,"") else None,
            gst_applicable=bool(request.data.get("gst_applicable",False)),
            mandatory=bool(request.data.get("mandatory",False)),
            conditional=bool(request.data.get("conditional",False)),
            refundable=bool(request.data.get("refundable",False)),
            payment_timing=str(request.data.get("payment_timing","upfront")),
            effective_date=request.data.get("effective_date") or None,
            expiry_date=request.data.get("expiry_date") or None,
            source_url=str(request.data.get("source_url","")).strip(),
            active=True,
        )
        return Response({"id": charge.id, "name": charge.name}, status=201)


class AdminLenderOfferAction(LenderResource):
    @transaction.atomic
    def post(self, request, offer_id, operation):
        w, me = self.authorize_admin(request)
        product = LenderProduct.objects.select_for_update().filter(workspace=w, pk=offer_id).first()
        if not product:
            return Response({"error": "Lender offer not found."}, status=404)
        if operation == "approve":
            product.approval_status = "approved"
            product.save(update_fields=["approval_status","updated_at"])
            LenderOfferApproval.objects.create(product=product, actor=str(me.get("name","Administrator")), status="approved", remarks=str(request.data.get("remarks","")))
            return Response({"id": product.id, "approval_status": product.approval_status})
        if operation == "publish":
            if product.approval_status != "approved":
                return Response({"error": "The offer must be approved before publication."}, status=400)
            product.published = True
            product.save(update_fields=["published","updated_at"])
            LenderOfferPublication.objects.create(
                product=product,
                published_by=str(me.get("name","Administrator")),
                effective_from=request.data.get("effective_from") or date.today(),
                effective_to=request.data.get("effective_to") or None,
                published=True,
            )
            return Response({"id": product.id, "published": True})
        return Response({"error": "Unknown offer operation."}, status=404)


class LenderApplications(LenderResource):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        w = workspace(request)
        _wid, actor = request.lending_identity
        person = next(
            (profile for profile in w.data.get("profiles", []) if profile["id"] == actor),
            None,
        )
        if person and person["role"] == "Sales Officer":
            raise PermissionDenied(
                "Sales Officers must use the shared LOS application workflow."
            )

    def get(self, request, application_id=None):
        w = workspace(request)
        qs = LenderApplicationRouting.objects.filter(
            application__workspace=w
        ).select_related("application","selected_offer","selected_offer__product","selected_offer__product__lender").order_by("-updated_at")
        if application_id:
            routing = qs.filter(application__application_number=application_id).first()
            if not routing:
                return Response({"error": "Application not found."}, status=404)
            return Response({
                "application_id": routing.application.application_number,
                "status": routing.status,
                "lender": routing.selected_offer.product.lender.name,
                "lender_reference": routing.lender_reference,
                "retry_count": routing.retry_count,
                "last_error": routing.last_error,
                "history": [{"status": h.status, "note": h.note, "changed_at": h.changed_at.isoformat()} for h in routing.status_history.all()],
            })
        return Response({"count": qs.count(), "results": [
            {"application_id": r.application.application_number, "status": r.status,
             "lender": r.selected_offer.product.lender.name, "lender_reference": r.lender_reference}
            for r in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        wid, actor = request.lending_identity
        b = request.data
        from ..models import AutoLoanApplication
        application = AutoLoanApplication.objects.filter(
            workspace=w, application_number=str(b.get("application_number",""))
        ).first()
        if not application:
            return Response({"error": "application_number is required and must belong to this workspace."}, status=400)
        product = LenderProduct.objects.filter(workspace=w, pk=b.get("offer_id"), active=True, published=True).first()
        if not product:
            return Response({"error": "Selected lender offer not found."}, status=404)
        rate = product.rates.filter(published=True, approval_status="approved").order_by("-created_at").first()
        if not rate:
            return Response({"error": "This offer has no approved published rate."}, status=400)
        vehicle_cost = dec(b.get("vehicle_cost"))
        loan_amount = dec(b.get("loan_amount"))
        down_payment = max(Decimal("0"), vehicle_cost - loan_amount)
        selected = SelectedLenderOffer.objects.create(
            workspace=w, owner=actor, product=product,
            rate=rate.quoted_rate or rate.minimum_rate or rate.maximum_rate,
            vehicle_cost=vehicle_cost, loan_amount=loan_amount,
            down_payment=down_payment, tenure_months=int(b.get("tenure_months",60)),
            offer_snapshot={
                "lender": product.lender.name, "product": product.name,
                "source": rate.verification_source or "Contact lender / quotation required",
            },
        )
        routing = LenderApplicationRouting.objects.create(application=application, selected_offer=selected)
        return Response({"application_id": application.application_number, "selected_offer_id": selected.id,
                         "routing_status": routing.status}, status=201)


class LenderApplicationAction(LenderResource):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        w = workspace(request)
        _wid, actor = request.lending_identity
        person = next(
            (profile for profile in w.data.get("profiles", []) if profile["id"] == actor),
            None,
        )
        if person and person["role"] == "Sales Officer":
            raise PermissionDenied(
                "Sales Officers cannot route or make decisions on lender applications."
            )

    @transaction.atomic
    def post(self, request, application_id, operation):
        w = workspace(request)
        wid, actor = request.lending_identity
        routing = LenderApplicationRouting.objects.select_for_update().select_related(
            "application","selected_offer","selected_offer__product","selected_offer__product__lender"
        ).filter(application__workspace=w, application__application_number=application_id).first()
        if not routing:
            return Response({"error": "Application not found."}, status=404)
        if operation == "consent":
            consented = request.data.get("consented") is True
            if not consented:
                return Response({"error": "Explicit consent is required."}, status=400)
            consent = CustomerApplicationConsent.objects.create(
                application=routing.application,
                selected_offer=routing.selected_offer,
                consent_text=str(request.data.get("consent_text","I consent to sharing application details with the selected lender.")),
                consented=True,
                consented_at=__import__("django.utils.timezone", fromlist=["now"]).now(),
                ip_address=request.META.get("REMOTE_ADDR"),
            )
            routing.status = "consent_pending"
            routing.save(update_fields=["status","updated_at"])
            return Response({"consent_id": consent.id, "routing_status": routing.status})
        if operation == "submit":
            consents = CustomerApplicationConsent.objects.filter(application=routing.application, selected_offer=routing.selected_offer, consented=True)
            if not consents.exists():
                return Response({"error": "Customer consent is required before submission."}, status=400)
            if routing.selected_offer.product.lender.integration_mode == "api":
                routing.status = "retry_pending"
            else:
                routing.status = "manual_referral"
            routing.submitted_at = __import__("django.utils.timezone", fromlist=["now"]).now()
            routing.save(update_fields=["status","submitted_at","updated_at"])
            routing.status_history.create(status=routing.status, note="Application routed by POTLA.", changed_by=actor)
            return Response({
                "application_id": application_id,
                "routing_status": routing.status,
                "acknowledgement": "Referral recorded. No lender acknowledgement was claimed.",
            })
        return Response({"error": "Unknown application operation."}, status=404)
