from django.urls import path

from .branch import (
    BranchApplications,
    BranchDashboard,
    BranchEmployees,
    BranchProfile,
)
from .branch_directory import (
    BranchDirectory,
    BranchDirectoryDetail,
)
from .geo_api import LocationCities, LocationDistricts, LocationStates

urlpatterns = [
    path("locations/states/", LocationStates.as_view()),
    path("locations/districts/", LocationDistricts.as_view()),
    path("locations/cities/", LocationCities.as_view()),
    path("branches/", BranchDirectory.as_view()),
    path("branches/<int:branch_id>/", BranchDirectoryDetail.as_view()),
    path("branch-manager/dashboard/", BranchDashboard.as_view()),
    path("branch-manager/profile/", BranchProfile.as_view()),
    path("branch-manager/employees/", BranchEmployees.as_view()),
    path("branch-manager/applications/", BranchApplications.as_view()),
]
