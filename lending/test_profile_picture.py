import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from .models import PrivateDocument


class ProfilePictureTests(TestCase):
    endpoint = "/api/v1/profile-picture/"

    def setUp(self):
        self.api = APIClient()
        self.api.get("/")
        response = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + response.json()["access"]
        )

    def image_upload(self, image_format="PNG"):
        image = Image.new("RGB", (40, 30), "navy")
        output = io.BytesIO()
        image.save(output, format=image_format)
        extension = image_format.lower()
        return SimpleUploadedFile(
            "profile." + extension,
            output.getvalue(),
            content_type="image/" + extension,
        )

    def test_authenticated_upload_get_and_delete(self):
        uploaded = self.api.post(
            self.endpoint,
            {"file": self.image_upload()},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.content)
        self.assertEqual(PrivateDocument.objects.count(), 1)

        picture = self.api.get(self.endpoint)
        self.assertEqual(picture.status_code, 200)
        self.assertEqual(picture["Content-Type"], "image/jpeg")
        decoded = Image.open(io.BytesIO(picture.content))
        self.assertEqual(decoded.size, (40, 30))

        removed = self.api.delete(self.endpoint)
        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertEqual(PrivateDocument.objects.count(), 0)
        self.assertEqual(self.api.get(self.endpoint).status_code, 204)

    def test_picture_is_private_to_the_authenticated_actor(self):
        uploaded = self.api.post(
            self.endpoint,
            {"file": self.image_upload()},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.content)

        switched = self.api.post(
            "/api/v1/workspace/role/",
            {"role": "Finance Manager"},
            format="json",
        )
        self.assertEqual(switched.status_code, 200, switched.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + switched.json()["access"]
        )
        self.assertEqual(self.api.get(self.endpoint).status_code, 204)

    def test_rejects_invalid_image_without_storing_it(self):
        invalid = SimpleUploadedFile(
            "not-an-image.png",
            b"not an image",
            content_type="image/png",
        )
        response = self.api.post(
            self.endpoint,
            {"file": invalid},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(PrivateDocument.objects.count(), 0)

    def test_requires_authentication(self):
        self.api.credentials()
        self.assertEqual(self.api.get(self.endpoint).status_code, 401)
