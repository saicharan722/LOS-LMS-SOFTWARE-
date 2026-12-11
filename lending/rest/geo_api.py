from django.db import IntegrityError, transaction
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import domain
from ..models import GeoCity, GeoDistrict, GeoState
from .branch_directory import identity


def create_permission(request):
    workspace, employee, role, broad = identity(request, "branches.manage")
    domain.require(broad, "Head Office administrator access is required.", 403)


class LocationStates(APIView):
    def get(self, request):
        identity(request)
        states = GeoState.objects.filter(is_active=True)
        return Response(
            {
                "count": states.count(),
                "results": [
                    {"state_id": item.pk, "code": item.code, "state": item.name}
                    for item in states
                ],
            }
        )

    @transaction.atomic
    def post(self, request):
        create_permission(request)
        code = str(request.data.get("code", "")).strip().upper()
        name = str(request.data.get("state", request.data.get("name", ""))).strip()
        domain.require(code and name, "State code and name are required.")
        domain.require(
            not GeoState.objects.filter(name__iexact=name).exists()
            and not GeoState.objects.filter(code__iexact=code).exists(),
            "A state with this code or name already exists.",
            409,
        )
        try:
            state = GeoState.objects.create(code=code, name=name)
        except IntegrityError:
            return Response({"detail": "A state with this code or name already exists."}, status=409)
        return Response(
            {"state_id": state.pk, "code": state.code, "state": state.name},
            status=201,
        )


class LocationDistricts(APIView):
    def get(self, request):
        identity(request)
        districts = GeoDistrict.objects.filter(is_active=True).select_related("state")
        state_id = request.query_params.get("state_id")
        if state_id:
            try:
                state_id = int(state_id)
            except ValueError:
                return Response({"detail": "state_id must be an integer."}, status=400)
            if state_id <= 0:
                return Response({"detail": "state_id must be a positive integer."}, status=400)
            districts = districts.filter(state_id=state_id)
        results = [
            {
                "district_id": item.pk,
                "district": item.name,
                "state_id": item.state_id,
                "state": item.state.name,
                "priority": item.priority,
            }
            for item in districts
        ]
        return Response({"count": len(results), "results": results})

    @transaction.atomic
    def post(self, request):
        create_permission(request)
        name = str(request.data.get("district", request.data.get("name", ""))).strip()
        try:
            state = GeoState.objects.get(
                pk=int(request.data.get("state_id")), is_active=True
            )
        except (ValueError, TypeError, GeoState.DoesNotExist):
            return Response({"detail": "Select an active configured state."}, status=400)
        domain.require(name, "District name is required.")
        domain.require(
            not GeoDistrict.objects.filter(state=state, name__iexact=name).exists(),
            "This district already exists in the selected state.",
            409,
        )
        try:
            district = GeoDistrict.objects.create(
                state=state,
                name=name,
                priority=request.data.get("priority", False) is True,
            )
        except IntegrityError:
            return Response({"detail": "This district already exists in the selected state."}, status=409)
        return Response(
            {
                "district_id": district.pk,
                "district": district.name,
                "state_id": state.pk,
                "state": state.name,
                "priority": district.priority,
            },
            status=201,
        )


class LocationCities(APIView):
    def get(self, request):
        identity(request)
        cities = GeoCity.objects.filter(is_active=True).select_related(
            "district__state"
        )
        district_id = request.query_params.get("district_id")
        if district_id:
            try:
                district_id = int(district_id)
            except ValueError:
                return Response({"detail": "district_id must be an integer."}, status=400)
            if district_id <= 0:
                return Response({"detail": "district_id must be a positive integer."}, status=400)
            cities = cities.filter(district_id=district_id)
        results = [
            {
                "city_id": item.pk,
                "city": item.name,
                "district_id": item.district_id,
                "district": item.district.name,
                "state_id": item.district.state_id,
                "state": item.district.state.name,
            }
            for item in cities
        ]
        return Response({"count": len(results), "results": results})

    @transaction.atomic
    def post(self, request):
        create_permission(request)
        name = str(request.data.get("city", request.data.get("name", ""))).strip()
        try:
            district = GeoDistrict.objects.select_related("state").get(
                pk=int(request.data.get("district_id")), is_active=True
            )
        except (ValueError, TypeError, GeoDistrict.DoesNotExist):
            return Response({"detail": "Select an active configured district."}, status=400)
        domain.require(name, "City name is required.")
        domain.require(
            not GeoCity.objects.filter(
                district=district, name__iexact=name
            ).exists(),
            "This city already exists in the selected district.",
            409,
        )
        aliases = request.data.get("aliases", [])
        if not isinstance(aliases, list) or any(
            not isinstance(alias, str) or not alias.strip() for alias in aliases
        ):
            return Response(
                {"detail": "aliases must be a list of non-empty strings."},
                status=400,
            )
        try:
            city = GeoCity.objects.create(
                district=district,
                name=name,
                aliases=[alias.strip() for alias in aliases],
            )
        except IntegrityError:
            return Response({"detail": "This city already exists in the selected district."}, status=409)
        return Response(
            {
                "city_id": city.pk,
                "city": city.name,
                "district_id": district.pk,
                "district": district.name,
                "state_id": district.state_id,
                "state": district.state.name,
            },
            status=201,
        )
