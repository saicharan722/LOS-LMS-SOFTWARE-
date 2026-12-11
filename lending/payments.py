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
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from .domain import DomainError, identity, require, ref, now, digest, string
from .models import Workspace, PaymentOrder, AuditEvent


def configured():
    return all(
        os.environ.get(k)
        for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET")
    )


def signed(raw, signature, secret):
    return bool(
        secret
        and re.fullmatch(r"[a-fA-F0-9]{64}", signature or "")
        and hmac.compare_digest(
            hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), signature
        )
    )


def provider(path, body=None):
    require(configured(), "Online checkout is not configured.", 503)
    token = base64.b64encode(
        (
            os.environ["RAZORPAY_KEY_ID"] + ":" + os.environ["RAZORPAY_KEY_SECRET"]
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
        not w.demo and p and p["role"] == "Customer" and p["active"],
        "Checkout requires a private customer account.",
        403,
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
        "key": os.environ["RAZORPAY_KEY_ID"],
    }


@transaction.atomic
def settle(paid):
    from .advance_emi import settle_auto_payment_if_present
    from .rest.closure import settle_foreclosure_payment_if_present

    foreclosure_result = settle_foreclosure_payment_if_present(paid)
    if foreclosure_result is not None:
        return foreclosure_result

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
            method="Razorpay · " + string(paid.get("method", "online"), 30),
            status="Successful",
        ),
    )
    d["notices"].insert(
        0,
        dict(
            id=ref("NT"),
            owner=o.owner,
            title="Payment received",
            text=f"Receipt {receipt} is available in payment history.",
            date=now(),
            read=False,
            page="EMI & payments",
        ),
    )
    d["audit"].insert(
        0,
        dict(
            id=ref("AUD"),
            actor="Payment gateway",
            role="Administrator",
            action="Payment captured",
            target=receipt,
            date=now(),
            detail="Verified provider capture " + string(paid["id"], 80),
        ),
    )
    o.state = "captured"
    o.receipt = receipt
    o.provider_payment = paid["id"]
    o.save(update_fields=["state", "receipt", "provider_payment"])
    w.save(update_fields=["data"])
    AuditEvent.objects.create(
        workspace=w,
        actor="razorpay",
        action="payment_captured",
        target=receipt,
        before_hash=before,
        after_hash=digest(d),
    )
    return {"reference": receipt, "message": "Payment confirmed."}


@never_cache
@require_http_methods(["GET", "POST"])
def checkout(request):
    if request.method == "GET":
        return JsonResponse({"enabled": configured()})
    try:
        require(configured(), "Online checkout is not configured.", 503)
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
        pid = string(b.get("razorpay_payment_id"), 80)
        require(
            re.fullmatch(r"pay_[A-Za-z0-9]+", pid)
            and signed(
                (o.id + "|" + pid).encode(),
                b.get("razorpay_signature"),
                os.environ.get("RAZORPAY_KEY_SECRET"),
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
    try:
        require(len(request.body) < 150000, "Payload too large.", 413)
        require(
            signed(
                request.body,
                request.headers.get("X-Razorpay-Signature", ""),
                os.environ.get("RAZORPAY_WEBHOOK_SECRET"),
            ),
            "Invalid webhook signature.",
            401,
        )
        event = json.loads(request.body)
        if event.get("event") == "payment.captured":
            paid = event["payload"]["payment"]["entity"]
            from .rest.closure import settle_foreclosure_payment_if_present

            if settle_foreclosure_payment_if_present(paid) is None:
                settle(paid)
        elif event.get("event") == "payment.failed":
            from .advance_emi import fail_auto_payment_if_present

            fail_auto_payment_if_present(event["payload"]["payment"]["entity"])
        elif event.get("event") in ("refund.created", "refund.processed", "refund.failed"):
            from .advance_emi import record_refund_event

            state = {
                "refund.created": "initiated",
                "refund.processed": "processed",
                "refund.failed": "failed",
            }[event["event"]]
            record_refund_event(event["payload"]["refund"]["entity"], state)
        elif event.get("event") == "payment.reversed":
            from .advance_emi import reverse_auto_payment_if_present

            reverse_auto_payment_if_present(event["payload"]["payment"]["entity"])
        return JsonResponse({"received": True})
    except DomainError as e:
        return JsonResponse({"error": str(e)}, status=e.status)
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": "Invalid event."}, status=400)
