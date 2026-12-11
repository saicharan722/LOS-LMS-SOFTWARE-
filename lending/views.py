import io
import json
import logging
from django.conf import settings
from django.db import connections
from django.http import JsonResponse, FileResponse, Http404
from django.shortcuts import render, redirect
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET
from .authentication import authentication
from .domain import identity, scope, operate, DomainError, require
from .models import Workspace, PrivateDocument

logger = logging.getLogger(__name__)


@ensure_csrf_cookie
@require_GET
def index(request):
    return render(request, "index.html")


@ensure_csrf_cookie
@require_GET
def portal_auth(request):
    return render(request, "index.html")


@never_cache
@require_http_methods(["GET", "POST"])
def portal(request):
    if not settings.LEGACY_API_ENABLED:
        return JsonResponse(
            {"error": "Use the authenticated /api/v1/ REST endpoints."}, status=410
        )
    try:
        if request.method == "GET":
            wid, actor = identity(request, create=True)
            return JsonResponse({"data": scope(Workspace.objects.get(pk=wid), actor)})
        require(request.content_type == "application/json", "Expected JSON.", 415)
        require(len(request.body) < 4400000, "Upload exceeds the limit.", 413)
        b = json.loads(request.body)
        require(isinstance(b, dict), "Invalid payload.")
        action = b.get("action", "")
        if action in (
            "login",
            "logout",
            "register",
            "request_otp",
            "verify_otp",
            "reset",
        ):
            result = authentication(request, action, b)
        else:
            result = operate(request, action, b)
        return JsonResponse(result, status=400 if result.get("error") else 200)
    except DomainError as e:
        return JsonResponse({"error": str(e)}, status=e.status)
    except (ValueError, TypeError, KeyError):
        return JsonResponse({"error": "Invalid request parameters."}, status=400)
    except Exception:
        logger.exception("Lending operation could not be completed")
        return JsonResponse(
            {"error": "The operation could not be completed. Please try again."},
            status=500,
        )


def sample_pdf(label, reference):
    # A self-contained, valid one-page PDF containing sample information only.
    text = f"BT /F1 20 Tf 50 770 Td (Lendora - Sample document) Tj 0 -45 Td /F1 12 Tf ({label}) Tj 0 -25 Td (Application: {reference}) Tj 0 -25 Td (Demonstration record. No private identity information.) Tj ET".encode(
        "ascii", "replace"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(text)} >>\nstream\n".encode() + text + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()
    )
    return bytes(pdf)


@never_cache
@require_GET
def document(request, identifier):
    try:
        wid, actor = identity(request)
        w = Workspace.objects.get(pk=wid)
        d = scope(w, actor)
        record = next((x for x in d["documents"] if x["id"] == identifier), None)
        require(record, "Document not found.", 404)
        if record.get("sample"):
            return FileResponse(
                io.BytesIO(sample_pdf(record["category"], record["app"])),
                as_attachment=True,
                filename=f"{identifier}.pdf",
                content_type="application/pdf",
            )
        f = PrivateDocument.objects.get(workspace=w, reference=identifier)
        return FileResponse(
            io.BytesIO(bytes(f.content)),
            as_attachment=True,
            filename=f.filename,
            content_type=f.content_type,
        )
    except DomainError as e:
        return JsonResponse({"error": str(e)}, status=e.status)
    except PrivateDocument.DoesNotExist:
        raise Http404


@require_GET
def health(request):
    try:
        connections["default"].ensure_connection()
        return JsonResponse({"ok": True})
    except Exception:
        return JsonResponse({"ok": False}, status=503)


@require_GET
def asset(request, folder, filename):
    if folder not in ("images", "fonts") or "/" in filename or ".." in filename:
        raise Http404
    return redirect(f"/assets/{folder}/{filename}")


@require_GET
def source_download(request):
    from .archive import build_archive

    output = io.BytesIO()
    build_archive(settings.BASE_DIR, output)
    output.seek(0)
    return FileResponse(
        output,
        as_attachment=True,
        filename="potla-los-lms.zip",
        content_type="application/zip",
    )
