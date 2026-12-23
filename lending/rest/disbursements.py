from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date, timedelta
import json
import os
from uuid import uuid4
from urllib.request import Request, urlopen
from urllib.error import URLError
from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView
from .. import access, domain
from ..models import (
    AutoLoanApplication, AutoLoanAccount, AutoEMISchedule, AutoSanction,
    AutoDisbursement, Branch, DisbursementApproval, DisbursementChecklist,
    DisbursementHistory, DisbursementTransaction, LoanDisbursement, Workspace,
)
from .branch import branch_identity

FINANCE_CHECKS=("sanction_verified","rate_emi_verified","charges_verified","down_payment_confirmed","documents_verified","beneficiary_verified")
BRANCH_CHECKS=("credit_approval","finance_verification","sanction_amount","kyc_verified","documents_executed","contribution_confirmed","vehicle_dealer_verified","dealer_bank_verified","insurance_vehicle_docs","conditions_clear","beneficiary_amount_match")

def identity(request, permission, branch=False):
    if branch: return branch_identity(request,permission)
    wid,actor=request.lending_identity
    w=Workspace.objects.get(pk=wid)
    me=access.authorize(w.data,actor,permission)
    return w,me,access.template_role(w.data,me),str(me.get("branch","")).strip(),False

def log(case,me,role,action,old,remarks="",ref=""):
    DisbursementHistory.objects.create(case=case,actor=me["id"],actor_role=role,action=action,previous_status=old or "",new_status=case.status,remarks=remarks,approval_reference=ref)

def notify(w,case,title,message,roles,customer=True):
    ids=set()
    for p in w.data.get("profiles",[]):
        if p.get("role") not in roles:
            continue
        if p.get("role")=="Branch Manager" and str(p.get("branch","")).strip()!=str(case.branch).strip():
            continue
        ids.add(p["id"])
    if customer: ids.add(case.owner)
    notices=w.data.setdefault("notices",[])
    for actor in ids:
        notices.insert(0,{"id":domain.ref("NT"),"owner":actor,"title":title,"text":message,"date":timezone.now().isoformat(),"read":False,"page":"Loan Disbursement Management"})
    w.save(update_fields=["data"])

def checks(values,required,label):
    domain.require(isinstance(values,dict),label+" checklist is required.")
    missing=[key for key in required if values.get(key) is not True]
    domain.require(not missing,"Complete mandatory checks: "+", ".join(missing)+".")

def serialize(case,w):
    hs=[{"action":h.action,"actor":h.actor,"actor_role":h.actor_role,"previous_status":h.previous_status,"new_status":h.new_status,"remarks":h.remarks,"approval_reference":h.approval_reference,"created_at":h.created_at.isoformat()} for h in case.history.all()]
    tx=[{"id":t.pk,"amount":str(t.amount),"status":t.status,"is_sandbox":t.is_sandbox,"provider_reference":t.provider_reference,"failure_reason":t.failure_reason,"created_at":t.created_at.isoformat(),"confirmed_at":t.confirmed_at.isoformat() if t.confirmed_at else ""} for t in case.transactions.all()]
    checklist_rows=[{"stage":x.stage,"values":x.values,"completed":x.completed,"completed_by":x.completed_by,"completed_at":x.completed_at.isoformat() if x.completed_at else ""} for x in case.checklists.all()]
    approval_rows=[{"actor":x.actor,"role":x.role,"decision":x.decision,"amount":str(x.amount),"reference":x.reference,"remarks":x.remarks,"created_at":x.created_at.isoformat()} for x in case.approvals.all()]
    app=case.application
    owner=next((p for p in w.data.get("profiles",[]) if p.get("id")==case.owner),{})
    details={}
    if app:
        sanction=getattr(app,"sanction",None)
        vehicle=app.vehicle; dealer=app.dealer
        details={"customer":owner.get("name","Customer"),"customer_id":app.owner,"mobile":owner.get("mobile",""),"email":owner.get("email",""),"address":owner.get("address",""),"kyc_status":owner.get("kyc","Not verified"),"pan_status":owner.get("panVerification","Not recorded"),"aadhaar_status":owner.get("aadhaarVerification","Not recorded"),"vehicle":{"manufacturer":vehicle.manufacturer,"model":vehicle.model,"variant":vehicle.variant,"on_road_price":str(vehicle.on_road_price),"dealer":dealer.name if dealer else "","dealer_code":dealer.code if dealer else "","dealer_status":dealer.status if dealer else "Not assigned","dealer_bank_verified":bool(dealer and dealer.status=="verified" and dealer.bank_account_last4),"dealer_bank_last4":dealer.bank_account_last4 if dealer and dealer.status=="verified" else ""},"requested_amount":str(app.requested_amount),"approved_amount":str(sanction.approved_amount if sanction else case.approved_amount),"down_payment":str(app.down_payment),"interest_rate":str(sanction.interest_rate if sanction else app.product.interest_rate),"tenure_months":sanction.tenure_months if sanction else app.requested_tenure_months,"credit_manager":next((a.actor for a in app.approvals.all() if a.role=="Credit Manager" and a.decision=="approved"),""),"credit_approval_date":sanction.issued_at.isoformat() if sanction else ""}
    if not app:
        legacy=next((x for x in w.data.get("applications",[]) if x.get("id")==case.application_reference),{})
        profile=next((x for x in w.data.get("profiles",[]) if x.get("id")==case.owner),{})
        vehicle=legacy.get("vehicleDetails") or {}
        credit=next((h for h in legacy.get("history",[]) if h.get("action")=="Approved"),{})
        details={"customer":profile.get("name","Customer"),"customer_id":case.owner,"mobile":profile.get("mobile",""),"email":profile.get("email",""),"address":profile.get("address",""),"kyc_status":profile.get("kyc","Not verified"),"pan_status":profile.get("panVerification","Not recorded"),"aadhaar_status":profile.get("aadhaarVerification","Not recorded"),"vehicle":{"manufacturer":vehicle.get("manufacturer",""),"model":vehicle.get("model",""),"variant":vehicle.get("variant",""),"on_road_price":str(vehicle.get("onRoadPrice",vehicle.get("on_road_price",0))),"dealer":vehicle.get("dealer",""),"dealer_code":vehicle.get("dealerCode",""),"dealer_status":vehicle.get("dealerStatus","Not recorded"),"dealer_bank_verified":vehicle.get("dealerBankVerified") is True,"dealer_bank_last4":""},"requested_amount":str(legacy.get("amount",0)),"approved_amount":str(legacy.get("recommended") or legacy.get("amount",0)),"down_payment":str(legacy.get("downPayment",legacy.get("down_payment",0))),"interest_rate":str(legacy.get("rate",0)),"tenure_months":legacy.get("tenure",0),"credit_manager":credit.get("actor",""),"credit_approval_date":credit.get("date","")}
    finance_profile=next((p for p in w.data.get("profiles",[]) if p.get("id")==case.finance_verified_by),{})
    return {"id":case.pk,"application_reference":case.application_reference,"branch":case.branch,"owner":owner.get("name",case.owner),"owner_id":case.owner,"status":case.status,"approved_amount":str(case.approved_amount),"final_disbursement_amount":str(case.final_disbursement_amount or case.approved_amount),"finance_verified_by":case.finance_verified_by,"finance_verified_by_name":finance_profile.get("name",case.finance_verified_by),"finance_verified_at":case.finance_verified_at.isoformat() if case.finance_verified_at else "","finance_remarks":case.finance_remarks,"checklist":case.checklist,"approved_by":case.approved_by,"approved_at":case.approved_at.isoformat() if case.approved_at else "","approval_reference":case.approval_reference,"approval_remarks":case.approval_remarks,"hold_reason":case.hold_reason,"history":hs,"transactions":tx,"checklists":checklist_rows,"approvals":approval_rows,"application":details}


def activate_successful_disbursement(case, transaction_record):
    app = case.application
    if app is None:
        w = case.workspace
        legacy = next((row for row in w.data.get("applications", []) if row.get("id") == case.application_reference), None)
        if legacy is None:
            raise domain.DomainError("The source application is unavailable for LMS activation.", 404)
        settled_on = timezone.now().date()
        first_due = settled_on + timedelta(days=30)
        legacy.update(stage="Disbursed", outstanding=float(transaction_record.amount), due=first_due.isoformat()+"T12:00:00+00:00", updated=timezone.now().isoformat())
        legacy.setdefault("history", []).append({"date": timezone.now().isoformat(), "action": "Disbursed", "actor": case.approved_by, "note": "Provider-confirmed disbursement "+transaction_record.provider_reference+"."})
        book = w.data.setdefault("finance", {"version":1,"disbursements":[],"entries":[],"events":[]})
        book.setdefault("disbursements", []).append({"id":"DSB-"+uuid4().hex[:10].upper(),"loan":case.application_reference,"owner":case.owner,"amount":float(transaction_record.amount),"reference":transaction_record.provider_reference,"settledOn":settled_on.isoformat(),"firstDue":first_due.isoformat()+"T12:00:00+00:00","postedAt":timezone.now().isoformat(),"actor":case.approved_by,"demo":transaction_record.is_sandbox})
        w.save(update_fields=["data"])
        return None
    if not transaction_record.provider_reference:
        raise domain.DomainError(
            "A verified provider transaction reference is required before LMS activation.",
            502,
        )
    if hasattr(app, "loan_account"):
        account = app.loan_account
    else:
        sanction = getattr(app, "sanction", None)
        interest_rate = sanction.interest_rate if sanction else app.product.interest_rate
        tenure = sanction.tenure_months if sanction else app.requested_tenure_months
        settled_on = timezone.now().date()
        account = AutoLoanAccount.objects.create(
            workspace=case.workspace,
            application=app,
            principal=transaction_record.amount,
            outstanding_principal=transaction_record.amount,
            interest_rate=interest_rate,
            tenure_months=tenure,
            disbursed_on=settled_on,
            first_emi_date=settled_on + timedelta(days=30),
            maturity_date=settled_on + timedelta(days=30 * tenure),
        )
        rate = interest_rate / Decimal("1200")
        factor = (Decimal("1") + rate) ** tenure
        emi = (
            transaction_record.amount * rate * factor / (factor - Decimal("1"))
            if rate
            else transaction_record.amount / tenure
        )
        emi = emi.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        balance = transaction_record.amount
        due = settled_on + timedelta(days=30)
        for number in range(1, tenure + 1):
            interest = (balance * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            principal = min(balance, emi - interest)
            closing = max(Decimal("0"), balance - principal)
            AutoEMISchedule.objects.get_or_create(
                account=account,
                installment_number=number,
                defaults={
                    "due_date": due,
                    "opening_balance": balance,
                    "emi_amount": emi,
                    "principal_component": principal,
                    "interest_component": interest,
                    "closing_balance": closing,
                },
            )
            balance = closing
            due += timedelta(days=30)
    if not hasattr(app, "disbursement"):
        settled_on = timezone.now().date()
        AutoDisbursement.objects.create(
            workspace=case.workspace,
            application=app,
            amount=transaction_record.amount,
            bank_reference=transaction_record.provider_reference,
            settled_on=settled_on,
            confirmed_by=case.approved_by,
        )
    app.status = "disbursed"
    app.save(update_fields=["status", "updated_at"])
    return account

class FinanceDisbursementReady(APIView):
    def get(self,request):
        w,me,role,branch,broad=identity(request,"finance.disbursement.prepare")
        apps=AutoLoanApplication.objects.filter(workspace=w,status="accepted").select_related("product","vehicle","dealer").prefetch_related("approvals")
        cases={c.application_reference:c for c in LoanDisbursement.objects.filter(workspace=w).select_related("application","application__product","application__vehicle","application__dealer").prefetch_related("history","transactions","demo_payments")}
        results=[];known=set()
        for app in apps:
            case=cases.get(app.application_number); owner=next((p for p in w.data.get("profiles",[]) if p.get("id")==app.owner),{})
            if case and case.demo_payments.exists(): continue
            app_branch=app.branch or owner.get("branch","")
            if role not in ("Administrator","Super Administrator","System Administrator","Finance Manager") and branch and app_branch!=branch: continue
            sanction=getattr(app,"sanction",None);amount=sanction.approved_amount if sanction else app.requested_amount
            details=serialize(case,w)["application"] if case else {"requested_amount":str(app.requested_amount),"approved_amount":str(amount),"down_payment":str(app.down_payment),"interest_rate":str(sanction.interest_rate if sanction else app.product.interest_rate),"tenure_months":sanction.tenure_months if sanction else app.requested_tenure_months}
            results.append({"application_reference":app.application_number,"owner":app.owner,"customer":owner.get("name","Customer"),"branch":app_branch,"approved_amount":str(amount),"status":case.status if case else "accepted","case":serialize(case,w) if case else None,"application":details})
            known.add(app.application_number)
        for legacy in w.data.get("applications",[]):
            if legacy.get("stage")!="Accepted" or legacy.get("id") in known: continue
            case=cases.get(legacy["id"])
            if case and case.demo_payments.exists(): continue
            owner=next((p for p in w.data.get("profiles",[]) if p.get("id")==legacy.get("owner")),{})
            app_branch=legacy.get("branch") or owner.get("branch","")
            if role not in ("Administrator","Super Administrator","System Administrator","Finance Manager") and branch and app_branch!=branch: continue
            results.append({"application_reference":legacy["id"],"owner":legacy.get("owner",""),"customer":owner.get("name","Customer"),"branch":app_branch,"approved_amount":str(legacy.get("recommended") or legacy.get("amount",0)),"status":case.status if case else "accepted","case":serialize(case,w) if case else None,"application":{"requested_amount":str(legacy.get("amount",0)),"approved_amount":str(legacy.get("recommended") or legacy.get("amount",0)),"down_payment":str(legacy.get("downPayment",legacy.get("down_payment",0))),"interest_rate":str(legacy.get("rate",0)),"tenure_months":legacy.get("tenure",0)}})
        return Response({"count":len(results),"results":results})

    @transaction.atomic
    def post(self,request):
        w,me,role,branch,broad=identity(request,"finance.disbursement.prepare")
        ref=str(request.data.get("application_reference","")).strip()
        app=AutoLoanApplication.objects.select_for_update(of=("self",)).filter(workspace=w,application_number=ref,status="accepted").select_related("product","vehicle","dealer").first()
        legacy=next((x for x in w.data.get("applications",[]) if x.get("id")==ref and x.get("stage")=="Accepted"),None)
        domain.require(app or legacy,"Only customer-accepted sanctioned loans can be prepared.",409)
        if app:
            owner=next((p for p in w.data.get("profiles",[]) if p.get("id")==app.owner),{})
            app_branch=app.branch or owner.get("branch","")
            sanction=getattr(app,"sanction",None)
            domain.require(sanction and sanction.accepted_at and sanction.expires_at>=timezone.now().date(),"A current, customer-accepted credit sanction is required.",409)
            domain.require(app.approvals.filter(role="Credit Manager",decision="approved").exists(),"Credit Manager approval is required.",409)
            amount=Decimal(str(sanction.approved_amount)); owner_id=app.owner
        else:
            owner=next((p for p in w.data.get("profiles",[]) if p.get("id")==legacy.get("owner")),{})
            app_branch=legacy.get("branch") or owner.get("branch","")
            domain.require(any(h.get("action")=="Approved" for h in legacy.get("history",[])),"Credit Manager approval is required.",409)
            amount=Decimal(str(legacy.get("recommended") or legacy.get("amount",0)));owner_id=legacy.get("owner","")
        domain.require(app_branch,"Assign this application to a branch first.")
        if role not in ("Administrator","Super Administrator","System Administrator","Finance Manager") and branch:
            domain.require(branch==app_branch,"Application is outside your branch.",403)
        checks(request.data.get("checklist"),FINANCE_CHECKS,"Finance")
        beneficiary_reference=str(request.data.get("beneficiary_reference","")).strip()[:80]
        domain.require(len(beneficiary_reference)>=3,"Enter the verified provider beneficiary reference.")
        case,created=LoanDisbursement.objects.select_for_update().get_or_create(workspace=w,application_reference=ref,defaults={"application":app,"branch":app_branch,"owner":owner_id,"status":"ready_for_branch","approved_amount":amount,"final_disbursement_amount":amount,"finance_verified_by":me["id"],"finance_verified_at":timezone.now(),"finance_remarks":str(request.data.get("remarks",""))[:3000],"beneficiary_reference":beneficiary_reference,"checklist":{"finance":request.data["checklist"],"branch":{}}})
        old=case.status
        if not created:
            domain.require(old in ("finance_review","failed","on_hold"),"This case is already with a Branch Manager.",409)
            case.application=app;case.branch=app_branch;case.owner=owner_id;case.status="ready_for_branch";case.approved_amount=amount;case.final_disbursement_amount=amount;case.finance_verified_by=me["id"];case.finance_verified_at=timezone.now();case.finance_remarks=str(request.data.get("remarks",""))[:3000];case.beneficiary_reference=beneficiary_reference;case.checklist={"finance":request.data["checklist"],"branch":{}};case.hold_reason="";case.save()
        DisbursementChecklist.objects.update_or_create(case=case,stage="finance",defaults={"values":request.data["checklist"],"completed":True,"completed_by":me["id"],"completed_at":timezone.now()})
        log(case,me,role,"finance_ready",old,case.finance_remarks)
        notify(w,case,"Ready for Branch disbursement approval",ref+" passed Finance verification.",("Branch Manager","Finance Manager","Credit Manager","Loan Officer"))
        return Response({"case":serialize(case,w),"message":"Finance verified; sent to the assigned Branch Manager."},status=201 if created else 200)


class BranchDisbursementCases(APIView):
    def get(self,request,case_id=None):
        w,me,role,branch,broad=identity(request,"disbursement.approve",True)
        qs=LoanDisbursement.objects.filter(workspace=w).select_related("application","application__product","application__vehicle","application__dealer").prefetch_related("history","transactions")
        if not broad: qs=qs.filter(branch=branch)
        if case_id is not None:
            case=qs.filter(pk=case_id).first();domain.require(case,"Disbursement case not found.",404)
            return Response(serialize(case,w))
        return Response({"count":qs.count(),"results":[serialize(c,w) for c in qs]})


class BranchPendingDisbursements(APIView):
    def get(self,request):
        w,me,role,branch,broad=identity(request,"disbursement.approve",True)
        qs=LoanDisbursement.objects.filter(
            workspace=w,
            status__in=("ready_for_branch","awaiting_head_office","on_hold","approved","processing"),
        ).select_related("application","application__product","application__vehicle","application__dealer").prefetch_related("history","transactions")
        if not broad:
            qs=qs.filter(branch=branch)
        return Response({"count":qs.count(),"results":[serialize(case,w) for case in qs]})


class BranchDisbursementHistory(APIView):
    def get(self,request):
        w,me,role,branch,broad=identity(request,"disbursement.approve",True)
        qs=LoanDisbursement.objects.filter(workspace=w).prefetch_related("history","transactions")
        if not broad:
            qs=qs.filter(branch=branch)
        return Response({"count":qs.count(),"results":[serialize(case,w) for case in qs]})

class BranchDisbursementAction(APIView):
    @transaction.atomic
    def post(self,request,case_id,operation):
        if operation=="execute":
            w,me,role,branch,broad=identity(request,"finance.disbursement.prepare")
            domain.require(
                role in ("Finance Manager","Administrator","Super Administrator","System Administrator"),
                "Only Finance Managers or authorized administrators can execute disbursements.",
                403,
            )
        else:
            w,me,role,branch,broad=identity(request,"disbursement.approve",True)
        case=LoanDisbursement.objects.select_for_update(of=("self",)).filter(workspace=w,pk=case_id).select_related("application","application__product","application__vehicle","application__dealer").first()
        domain.require(
            case and (operation=="execute" or broad or case.branch==branch),
            "Disbursement case not found.",
            404,
        )
        old=case.status; remarks=str(request.data.get("remarks","")).strip()[:3000]
        if operation=="approve":
            domain.require(old in ("ready_for_branch","awaiting_head_office","on_hold"),"Case is not awaiting approval.",409)
            domain.require(len(remarks)>=4,"Approval remarks are required.")
            domain.require(case.finance_verified_at is not None,"Finance Manager verification is incomplete.")
            finance_values=(case.checklist or {}).get("finance",{})
            missing_finance=[key for key in FINANCE_CHECKS if finance_values.get(key) is not True]
            domain.require(not missing_finance,"Finance verification is incomplete: "+", ".join(missing_finance)+".")
            app=case.application
            if app is not None:
                credit_approved=app.approvals.filter(role="Credit Manager",decision="approved").exists()
            else:
                source=next((row for row in w.data.get("applications",[]) if row.get("id")==case.application_reference),{})
                credit_approved=source.get("stage")=="Accepted" and any(h.get("action")=="Approved" for h in source.get("history",[]))
            domain.require(credit_approved,"Credit Manager approval is incomplete.")
            checks(request.data.get("checklist"),BRANCH_CHECKS,"Branch Manager")
            try: amount=Decimal(str(request.data.get("amount")))
            except (InvalidOperation,TypeError): amount=Decimal("0")
            domain.require(amount==case.approved_amount,"Amount must match the approved sanction.")
            br=Branch.objects.filter(workspace=w,branch_name=case.branch,verified=True,operational_status="Active").first()
            limit=br.branch_manager_disbursement_limit if br else None
            ref="DAPR-"+uuid4().hex[:12].upper()
            case.final_disbursement_amount=amount;case.checklist={**(case.checklist or {}),"branch":request.data["checklist"]};case.approved_by=me["id"];case.approved_at=timezone.now();case.approval_reference=ref;case.approval_remarks=remarks;case.hold_reason=""
            case.status="awaiting_head_office" if limit is not None and amount>limit and role=="Branch Manager" else "approved";case.save()
            DisbursementChecklist.objects.update_or_create(
                case=case,
                stage="branch",
                defaults={
                    "values": request.data["checklist"],
                    "completed": True,
                    "completed_by": me["id"],
                    "completed_at": timezone.now(),
                },
            )
            DisbursementApproval.objects.create(
                case=case,
                actor=me["id"],
                role=role,
                decision=case.status,
                amount=amount,
                reference=ref,
                remarks=remarks,
            )
            log(case,me,role,"limit_escalation" if case.status=="awaiting_head_office" else "approve",old,remarks,ref)
            notify(w,case,"Disbursement approval status",ref+" / "+case.status.replace("_"," "),("Finance Manager","Credit Manager","Loan Officer"))
            return Response({"case":serialize(case,w),"message":"Routed to Head Office because the case exceeds the Branch Manager limit." if case.status=="awaiting_head_office" else "Approval recorded. Payment execution remains a separate step."})
        if operation=="reject":
            domain.require(old in ("ready_for_branch","awaiting_head_office","on_hold"),"Case cannot be rejected now.",409)
            domain.require(len(remarks)>=5,"Rejection reason is required.")
            case.status="rejected";case.approval_remarks=remarks;case.save()
            rejection_reference="DREJ-"+uuid4().hex[:12].upper()
            DisbursementApproval.objects.create(
                case=case,actor=me["id"],role=role,decision="rejected",
                amount=case.final_disbursement_amount or case.approved_amount,
                reference=rejection_reference,remarks=remarks,
            )
            log(case,me,role,"reject",old,remarks,rejection_reference)
            notify(w,case,"Disbursement rejected",rejection_reference+": "+remarks,("Finance Manager","Credit Manager"))
        elif operation=="hold":
            domain.require(old in ("ready_for_branch","awaiting_head_office","approved"),"Case cannot be held now.",409)
            domain.require(len(remarks)>=5,"Hold reason is required.")
            hold_reference="DHOLD-"+uuid4().hex[:12].upper()
            case.status="on_hold";case.hold_reason=remarks;case.save()
            DisbursementApproval.objects.create(case=case,actor=me["id"],role=role,decision="on_hold",amount=case.final_disbursement_amount or case.approved_amount,reference=hold_reference,remarks=remarks)
            log(case,me,role,"hold",old,remarks,hold_reference)
            notify(w,case,"Disbursement on hold",hold_reference+": "+remarks,("Finance Manager","Credit Manager","Loan Officer"))
        elif operation=="execute":
            domain.require(old in ("approved","processing"),"Branch Manager approval is required before Finance can execute payment.",409)
            domain.require(
                case.approvals.filter(decision="approved").exists(),
                "A recorded Branch Manager approval is required before payment execution.",
                409,
            )
            idempotency=str(request.data.get("idempotency_key") or request.META.get("HTTP_IDEMPOTENCY_KEY") or case.approval_reference).strip()
            domain.require(idempotency,"An idempotency key is required.")
            existing=DisbursementTransaction.objects.filter(case=case,idempotency_key=idempotency).first()
            if existing and existing.status != "processing":
                return Response({"status":existing.status,"provider_reference":existing.provider_reference,"failure_reason":existing.failure_reason,"message":"This execution request was already recorded."})
            amount=case.final_disbursement_amount or case.approved_amount
            tx=existing or DisbursementTransaction.objects.create(case=case,idempotency_key=idempotency,amount=amount,status="processing",is_sandbox=os.environ.get("DISBURSEMENT_TEST_MODE","").lower()=="true",created_by=me["id"])
            provider_url=os.environ.get("DISBURSEMENT_PROVIDER_URL","").strip()
            provider_token=os.environ.get("DISBURSEMENT_PROVIDER_TOKEN","").strip()
            if tx.is_sandbox:
                tx.status="failed"
                tx.failure_reason="Sandbox/test mode is enabled; no real payment transfer was initiated."
                tx.save(update_fields=["status","failure_reason"])
                log(case,me,role,"sandbox_execution_blocked",old,tx.failure_reason,idempotency)
                return Response({
                    "error":tx.failure_reason,
                    "status":"sandbox_blocked",
                    "sandbox":True,
                    "case":serialize(case,w),
                },status=503)
            if not provider_url or not provider_token:
                tx.status="failed";tx.failure_reason="No authorized outbound bank/payment provider is configured.";tx.save(update_fields=["status","failure_reason"])
                case.status="failed";case.save(update_fields=["status","updated_at"])
                log(case,me,role,"execution_failed",old,tx.failure_reason,idempotency)
                notify(w,case,"Disbursement execution failed",tx.failure_reason,("Finance Manager","Credit Manager","Loan Officer"))
                return Response({"error":tx.failure_reason,"status":"failed","sandbox":tx.is_sandbox},status=503)
            dealer=case.application.dealer if case.application else None
            beneficiary_reference=str(request.data.get("beneficiary_reference") or case.beneficiary_reference or (dealer.bank_account_last4 if dealer else "")).strip()
            domain.require(beneficiary_reference,"Authorized beneficiary bank reference is required.")
            payload={"idempotency_key":idempotency,"application_reference":case.application_reference,"amount":str(amount),"currency":"INR","beneficiary_type":case.disbursement_type,"beneficiary_reference":beneficiary_reference,"approval_reference":case.approval_reference}
            req=Request(provider_url,data=json.dumps(payload).encode("utf-8"),headers={"Authorization":"Bearer "+provider_token,"Content-Type":"application/json","Idempotency-Key":idempotency},method="POST")
            try:
                with urlopen(req,timeout=20) as response:
                    remote=json.loads(response.read().decode("utf-8"))
            except (URLError,ValueError,TimeoutError):
                tx.status="failed";tx.failure_reason="Bank/payment provider unavailable.";tx.save(update_fields=["status","failure_reason"])
                case.status="failed";case.save(update_fields=["status","updated_at"])
                log(case,me,role,"execution_failed",old,tx.failure_reason,idempotency)
                notify(w,case,"Disbursement execution failed",tx.failure_reason,("Finance Manager","Credit Manager","Loan Officer"))
                return Response({"error":tx.failure_reason,"status":"failed"},status=502)
            provider_reference=str(remote.get("provider_reference") or remote.get("transaction_id") or "").strip()
            remote_status=str(remote.get("status","")).lower()
            if remote_status in ("succeeded","success","captured","settled","completed"):
                domain.require(provider_reference,"Verified success requires a provider transaction reference.")
                tx.status="succeeded";tx.provider_reference=provider_reference;tx.confirmed_at=timezone.now();tx.save(update_fields=["status","provider_reference","confirmed_at"])
                account=activate_successful_disbursement(case,tx)
                case.status="disbursed";case.save(update_fields=["status","updated_at"])
                log(case,me,role,"payment_confirmed",old,provider_reference,provider_reference)
                notify(w,case,"Loan disbursed successfully","Disbursement confirmed and LMS loan account activated.",("Finance Manager","Credit Manager","Loan Officer"))
                if not tx.is_sandbox:
                    from ..customer_notifications import queue_customer_email

                    queue_customer_email(
                        workspace=w,
                        recipient_actor=case.owner,
                        event_key=f"loan-disbursed-{case.pk}-{tx.pk}",
                        event_type="loan_disbursed",
                        subject="POTLA FINANCE SOLUTIONS – Loan Disbursed Successfully",
                        template_name="loan_disbursed",
                        context={
                            "application_reference": case.application_reference,
                            "loan_account_number": account.account_number if account else "",
                            "disbursed_amount": str(tx.amount),
                            "disbursement_amount": str(tx.amount),
                            "bank_reference": provider_reference,
                            "disbursement_reference": provider_reference,
                            "event_date": timezone.localtime().strftime(
                                "%d %B %Y, %I:%M %p"
                            ),
                        },
                    )
                return Response({"status":"disbursed","provider_reference":provider_reference,"loan_account":account.account_number if account else None,"case":serialize(case,w)})
            if remote_status in ("failed","declined","rejected"):
                tx.status="failed";tx.provider_reference=provider_reference;tx.failure_reason=str(remote.get("failure_reason") or "Provider rejected the disbursement.")[:3000];tx.save(update_fields=["status","provider_reference","failure_reason"])
                case.status="failed";case.save(update_fields=["status","updated_at"])
                log(case,me,role,"execution_failed",old,tx.failure_reason,provider_reference)
                notify(w,case,"Disbursement execution failed",tx.failure_reason,("Finance Manager","Credit Manager","Loan Officer"))
                return Response({"status":"failed","provider_reference":provider_reference,"failure_reason":tx.failure_reason},status=502)
            tx.provider_reference=provider_reference;tx.save(update_fields=["provider_reference"])
            case.status="processing";case.save(update_fields=["status","updated_at"])
            log(case,me,role,"execution_processing",old,"Provider accepted the request.",provider_reference)
            return Response({"status":"processing","provider_reference":provider_reference,"case":serialize(case,w)},status=202)
        else: domain.require(False,"Unknown disbursement operation.",404)
        return Response({"case":serialize(case,w),"message":"Disbursement case updated."})
