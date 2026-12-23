import io
import warnings
from hashlib import sha256

from django.db import transaction
from django.http import HttpResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import domain
from ..models import PrivateDocument, Workspace


MAX_UPLOAD_BYTES = 3 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000
MAX_IMAGE_SIZE = (640, 640)
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


def picture_reference(actor):
    digest = sha256(str(actor).encode("utf-8")).hexdigest()
    return "profile-picture-" + digest


def normalized_picture(upload):
    domain.require(upload.size > 0, "Choose an image to upload.")
    domain.require(
        upload.size <= MAX_UPLOAD_BYTES,
        "Profile pictures must be 3 MB or smaller.",
        413,
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(upload)
            domain.require(
                image.format in ALLOWED_FORMATS,
                "Upload a JPEG, PNG, or WebP image.",
            )
            width, height = image.size
            domain.require(
                width > 0
                and height > 0
                and width * height <= MAX_IMAGE_PIXELS,
                "Image dimensions are too large.",
                413,
            )
            image.load()
            image = ImageOps.exif_transpose(image)
            image.thumbnail(MAX_IMAGE_SIZE, Image.Resampling.LANCZOS)
            if "A" in image.getbands():
                rgba = image.convert("RGBA")
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
                image = rgb
            else:
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=86, optimize=True)
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as exc:
        raise domain.DomainError(
            "The uploaded file is not a valid supported image."
        ) from exc
    return output.getvalue()


class ProfilePicture(APIView):
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        workspace_id, actor = request.lending_identity
        picture = PrivateDocument.objects.filter(
            workspace_id=workspace_id,
            owner=actor,
            reference=picture_reference(actor),
        ).first()
        if not picture:
            response = Response(status=204)
        else:
            response = HttpResponse(bytes(picture.content), content_type="image/jpeg")
            response["Content-Disposition"] = 'inline; filename="profile-picture.jpg"'
            response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response

    @transaction.atomic
    def post(self, request):
        workspace_id, actor = request.lending_identity
        upload = request.FILES.get("file")
        domain.require(upload, "Choose a profile picture to upload.")
        image_bytes = normalized_picture(upload)
        workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
        PrivateDocument.objects.update_or_create(
            workspace=workspace,
            reference=picture_reference(actor),
            defaults={
                "owner": actor,
                "filename": "profile-picture.jpg",
                "content_type": "image/jpeg",
                "content": image_bytes,
            },
        )
        return Response({"message": "Profile picture updated."})

    @transaction.atomic
    def delete(self, request):
        workspace_id, actor = request.lending_identity
        PrivateDocument.objects.filter(
            workspace_id=workspace_id,
            owner=actor,
            reference=picture_reference(actor),
        ).delete()
        return Response({"message": "Profile picture removed."})
