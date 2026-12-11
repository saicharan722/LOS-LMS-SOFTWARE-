from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as base_handler
from ..domain import DomainError


def exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return Response({"error": str(exc)}, status=exc.status)
    if isinstance(exc, DjangoValidationError):
        return Response({"error": "Invalid request value."}, status=400)
    response = base_handler(exc, context)
    if response is not None:
        if isinstance(response.data, dict) and "detail" in response.data:
            response.data = {"error": str(response.data["detail"])}
        elif isinstance(response.data, dict):
            response.data = {
                "error": " ".join(
                    f"{k}: {' '.join(map(str, v)) if isinstance(v, list) else v}"
                    for k, v in response.data.items()
                ),
                "fields": response.data,
            }
    return response
