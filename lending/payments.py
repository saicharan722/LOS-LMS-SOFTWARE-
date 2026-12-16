"""Optional Razorpay hosted checkout. No card data is stored by Lendora."""

import base64
import calendar
import hashlib
import hmac
import json
import os
import re
from datetime import datetime
from urllib.request import Request, urlopen
from urllib.error import URLError
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from .domain import DomainError, identity, require, ref, now, digest, string
from .models import Workspace, PaymentOrder, AuditEvent, RazorpayWebhookEvent


def razorpay_setting(name):
    value = os.environ.get(name)
    if value is None:
        value = getattr(settings, name, "")
    return str(value or "").strip()


def provider_credentials_configured():
    return all(
        razorpay_setting(name)
        for name in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET")
    )


def demo_checkout_configured():
    return (
        razorpay_setting("RAZORPAY_MODE").lower() == "test"
        and razorpay_setting("RAZORPAY_KEY_ID").startswith("rzp_test_")
        and bool(razorpay_setting("RAZORPAY_KEY_SECRET"))
    )


def configured(workspace=None):
    if workspace is not None and workspace.demo:
        return demo_checkout_configured()
    mode = razorpay_setting("RAZORPAY_MODE").lower() or "test"
    key_id = razorpay_setting("RAZORPAY_KEY_ID")
    key_secret = razorpay_setting("RAZORPAY_KEY_SECRET")
    if mode == "test":
        return key_id.startswith("rzp_test_") and bool(key_secret)
    if mode == "live":
        return (
            key_id.startswith("rzp_live_")
            and bool(key_secret)
            and bool(razorpay_setting("RAZORPAY_WEBHOOK_SECRET"))
        )
    return False


def signed(raw, signature, secret):
    return bool(
        secret
        and re.fullmatch(r"[a-fA-F0-9]{64}", signature or "")
        and hmac.compare_digest(
            hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), signature
        )
    )


def provider(path, body=None):
    require(provider_credentials_configured(), "Online checkout is not configured.", 503)
    token = base64.b64encode(
        (
            razorpay_setting("RAZORPAY_KEY_ID")
            + ":"
            + razorpay_setting("RAZORPAY_KEY_SECRET")
        ).encode()
    ).decode()
    req = Request(
        "https://api.razorpay.com/v1/" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Basic " + token, "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urlopen(req, timeout=15) as response:
            return json.load(response)
    except (URLError, ValueError, TimeoutError):
        raise DomainError(
            "Payment provider unavailable. Check your history before retrying.", 502
        )


@transaction.atomic
def create_order(request, b):
    wid, actor = identity(request)
    w = Workspace.objects.select_for_update().get(pk=wid)
    p = next((p for p in w.data["profiles"] if p["id"] == actor), None)
    require(
        p and p["role"] == "Customer" and p["active"],
        "Checkout requires an active customer account.",
        403,
    )
    require(
        configured(w),
        "Demo checkout requires Razorpay test credentials; live payments are disabled in demo workspaces."
        if w.demo
        else "Online checkout is not configured.",
        503,
    )
    a = next(
        (
            a
            for a in w.data["applications"]
            if a["id"] == b.get("loan") and a["owner"] == actor
        ),
        None,
    )
    require(
        a
        and a["stage"] == "Disbursed"
        and a["outstanding"] > 0
        and a["due"] == b.get("due"),
        "This instalment is no longer payable.",
    )
    interest = round(a["outstanding"] * a["rate"] / 1200)
    amount = min(a["emi"], a["outstanding"] + interest)
    require(amount > interest, "Contact support to review this schedule.")
    order = PaymentOrder.objects.filter(workspace=w, loan=a["id"], due=a["due"]).first()
    if not order:
        remote = provider(
            "orders",
            {
                "amount": amount * 100,
                "currency": "INR",
                "receipt": ref("LD"),
                "notes": {"loan_reference": a["id"]},
            },
        )
        require(
            re.fullmatch(r"order_[A-Za-z0-9]+", remote.get("id", ""))
            and remote.get("amount") == amount * 100
            and remote.get("currency") == "INR",
            "Invalid provider order.",
            502,
        )
        order = PaymentOrder.objects.create(
            id=remote["id"],
            workspace=w,
            owner=actor,
            loan=a["id"],
            due=a["due"],
            amount=amount,
            principal=amount - interest,
            interest=interest,
            balance_before=a["outstanding"],
        )
    require(order.state == "created", "This order is already processed.")
    return {
        "order": order.id,
        "amount": order.amount * 100,
        "currency": "INR",
        "key": razorpay_setting("RAZORPAY_KEY_ID"),
    }


@transaction.atomic
def settle(paid):
    from .advance_emi import settle_auto_payment_if_present
    from .rest.closure import settle_foreclosure_payment_if_present
    from .rest.customer_emi import settle_regular_emi_payment_if_present

    foreclosure_result = settle_foreclosure_payment_if_present(paid)
    if foreclosure_result is not None:
        return foreclosure_result

    regular_emi_result = settle_regular_emi_payment_if_present(paid)
    if regular_emi_result is not None:
        return regular_emi_result

    advance_result = settle_auto_payment_if_present(paid)
    if advance_result is not None:
        return advance_result
    require(
        paid.get("status") == "captured"
        and paid.get("captured") is True
        and paid.get("currency") == "INR"
        and not paid.get("amount_refunded", 0),
        "Capture not confirmed. Check payment history before retrying.",
        409,
    )
    o = PaymentOrder.objects.select_for_update().filter(id=paid.get("order_id")).first()
    require(
        o and o.amount * 100 == paid.get("amount"),
        "Payment does not match an order.",
        404,
    )
    if o.state == "captured":
        require(
            o.provider_payment == paid.get("id"),
            "Order already settled by a different payment.",
            409,
        )
        return {"reference": o.receipt, "message": "Payment already recorded."}
    w = Workspace.objects.select_for_update().get(pk=o.workspace_id)
    d = w.data
    a = next(
        (a for a in d["applications"] if a["id"] == o.loan and a["owner"] == o.owner),
        None,
    )
    require(
        a
        and a["stage"] == "Disbursed"
        and a["due"] == o.due
        and a["outstanding"] == o.balance_before,
        "Captured payment requires manual reconciliation. Do not pay again.",
        409,
    )
    before = digest(d)
    receipt = ref("TXN")
    a["outstanding"] -= o.principal
    due = datetime.fromisoformat(a["due"].replace("Z", "+00:00"))
    m = due.month % 12 + 1
    y = due.year + (due.month == 12)
    a["due"] = due.replace(
        year=y, month=m, day=min(due.day, calendar.monthrange(y, m)[1])
    ).isoformat()
    if not a["outstanding"]:
        a["stage"] = "Repaid"
    d["payments"].insert(
        0,
        dict(
            id=receipt,
            app=a["id"],
            owner=o.owner,
            product=a["product"],
            amount=o.amount,
            principal=o.principal,
            interest=o.interest,
            date=now(),
            dueDate=o.due,
            postedAt=now(),
            balanceAfter=a["outstanding"],
            method=("Razorpay Test · " if w.demo else "Razorpay · ")
            + string(paid.get("method", "online"), 30),
            status="Successful",
        ),
    )
    d["notices"].insert(
        0,
        dict(
            id=ref("NT"),
            owner=o.owner,
            title="DEMO payment received" if w.demo else "Payment received",
            text=(
                f"Razorpay test payment recorded. No real funds were moved. Receipt {receipt} is in payment history."
                if w.demo
                else f"Receipt {receipt} is available in payment history."
            ),
            date=now(),
            read=False,
            page="EMI & payments",
        ),
    )
    d["audit"].insert(
        0,
        dict(
            id=ref("AUD"),
            actor="Razorpay Test Gateway" if w.demo else "Payment gateway",
            role="Payment gateway (DEMO)" if w.demo else "Administrator",
            action="DEMO test payment captured" if w.demo else "Payment captured",
            target=receipt,
            date=now(),
            detail=(
                "Verified Razorpay test-mode capture; no real funds moved. "
                if w.demo
                else "Verified provider capture "
            )
            + string(paid["id"], 80),
        ),
    )
    o.state = "captured"
    o.receipt = receipt
    o.provider_payment = paid["id"]
    o.save(update_fields=["state", "receipt", "provider_payment"])
    w.save(update_fields=["data"])
    AuditEvent.objects.create(
        workspace=w,
        actor="razorpay_test" if w.demo else "razorpay",
        action="demo_test_payment_captured" if w.demo else "payment_captured",
        target=receipt,
        before_hash=before,
        after_hash=digest(d),
    )
    return {
        "reference": receipt,
        "message": (
            "Razorpay test payment verified in DEMO mode. No real funds were moved."
            if w.demo
            else "Payment confirmed."
        ),
    }


@never_cache
@require_http_methods(["GET", "POST"])
def checkout(request):
    if request.method == "GET":
        return JsonResponse({"enabled": configured()})
    try:
        require(request.content_type == "application/json", "Expected JSON.", 415)
        b = json.loads(request.body)
        if b.get("action") == "order":
            return JsonResponse(create_order(request, b))
        require(b.get("action") == "verify", "Unknown checkout request.")
        wid, actor = identity(request)
        o = PaymentOrder.objects.filter(
            id=b.get("razorpay_order_id"), owner=actor, workspace_id=wid
        ).first()
        require(o, "Order not found.", 404)
        require(
            configured(o.workspace),
            "Demo checkout requires Razorpay test credentials; live payments are disabled in demo workspaces."
            if o.workspace.demo
            else "Online checkout is not configured.",
            503,
        )
        pid = string(b.get("razorpay_payment_id"), 80)
        require(
            re.fullmatch(r"pay_[A-Za-z0-9]+", pid)
            and signed(
                (o.id + "|" + pid).encode(),
                b.get("razorpay_signature"),
                razorpay_setting("RAZORPAY_KEY_SECRET"),
            ),
            "Payment signature verification failed.",
        )
        paid = provider("payments/" + pid)
        require(
            paid.get("id") == pid and paid.get("order_id") == o.id,
            "Provider payment did not match the order.",
        )
        return JsonResponse(settle(paid))
    except DomainError as e:
        return JsonResponse({"error": str(e)}, status=e.status)
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": "Invalid checkout request."}, status=400)


# This machine-to-machine endpoint authenticates the raw message rather than a browser session.
@csrf_exempt
@require_POST
def webhook(request):
    webhook_event = None
    try:
        require(len(request.body) < 150000, "Payload too large.", 413)
        event = json.loads(request.body)
        event_name = str(event.get("event", ""))[:80]
        webhook_secret = (
            os.environ.get("RAZORPAYX_WEBHOOK_SECRET")
            if event_name.startswith("payout.")
            else razorpay_setting("RAZORPAY_WEBHOOK_SECRET")
        )
        require(
            signed(
                request.body,
                request.headers.get("X-Razorpay-Signature", ""),
                webhook_secret,
            ),
            "Invalid webhook signature.",
            401,
        )
        body_sha256 = hashlib.sha256(request.body).hexdigest()
        payload_reference = ""
        for entity_name in ("payment", "payout", "refund", "order"):
            payload_reference = str(
                event.get("payload", {})
                .get(entity_name, {})
                .get("entity", {})
                .get("id", "")
            ).strip()
            if payload_reference:
                break
        event_id = str(event.get("id", "")).strip() or "sha256:" + body_sha256
        webhook_event, created = RazorpayWebhookEvent.objects.get_or_create(
            event_id=event_id[:128],
            defaults={
                "event_name": event_name,
                "payload_reference": payload_reference[:100],
                "body_sha256": body_sha256,
            },
        )
        if not created and webhook_event.processing_status in ("processed", "duplicate"):
            return JsonResponse({"received": True, "duplicate": True})
        if webhook_event.processing_status == "failed":
            webhook_event.processing_status = "received"
            webhook_event.error_message = ""
            webhook_event.save(update_fields=["processing_status", "error_message"])
        if event_name == "payment.captured":
            paid = event["payload"]["payment"]["entity"]
            from .rest.closure import settle_foreclosure_payment_if_present

            if settle_foreclosure_payment_if_present(paid) is None:
                settle(paid)
        elif event_name == "payment.failed":
            from .advance_emi import fail_auto_payment_if_present

            payment_entity = event["payload"]["payment"]["entity"]
            result = fail_auto_payment_if_present(payment_entity)
            if result is None:
                from .rest.customer_emi import record_regular_emi_failure

                record_regular_emi_failure(payment_entity)
        elif event_name.startswith("payout."):
            entity = event.get("payload", {}).get("payout", {}).get("entity", {})
            from .rest.dealer_disbursements import record_verified_payout_webhook

            record_verified_payout_webhook(event_name, entity)
        elif event_name in ("refund.created", "refund.processed", "refund.failed"):
            from .advance_emi import record_refund_event

            state = {
                "refund.created": "initiated",
                "refund.processed": "processed",
                "refund.failed": "failed",
            }[event_name]
            record_refund_event(event["payload"]["refund"]["entity"], state)
        elif event_name == "payment.reversed":
            from .advance_emi import reverse_auto_payment_if_present

            reverse_auto_payment_if_present(event["payload"]["payment"]["entity"])
        webhook_event.processing_status = "processed"
        webhook_event.processed_at = timezone.now()
        webhook_event.save(update_fields=["processing_status", "processed_at"])
        return JsonResponse({"received": True})
    except DomainError as e:
        if webhook_event is not None:
            webhook_event.processing_status = "failed"
            webhook_event.error_message = str(e)[:200]
            webhook_event.save(update_fields=["processing_status", "error_message"])
        return JsonResponse({"error": str(e)}, status=e.status)
    except (ValueError, KeyError, TypeError):
        if webhook_event is not None:
            webhook_event.processing_status = "failed"
            webhook_event.error_message = "Invalid event."
            webhook_event.save(update_fields=["processing_status", "error_message"])
        return JsonResponse({"error": "Invalid event."}, status=400)
