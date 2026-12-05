"""URL routes for the roster API, mounted under ``/api/``."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from roster.api.views import (
    ClientViewSet,
    CompanyView,
    ConflictListView,
    ConflictStatusView,
    EmployeeViewSet,
    LoginView,
    LogoutView,
    MeView,
    MyAvailabilityView,
    MyProfileView,
    MyRosterView,
    OperatingRuleViewSet,
    PodViewSet,
    RosterViewSet,
    client_dashboard,
    company_dashboard,
    csrf_view,
)

router = DefaultRouter()
router.register("employees", EmployeeViewSet, basename="employee")
router.register("clients", ClientViewSet, basename="client")
router.register("pods", PodViewSet, basename="pod")
router.register("operating-rules", OperatingRuleViewSet, basename="operating-rule")
router.register("rosters", RosterViewSet, basename="roster")

urlpatterns = [
    path("auth/csrf/", csrf_view, name="auth-csrf"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("me/", MeView.as_view(), name="me"),
    path("me/profile/", MyProfileView.as_view(), name="me-profile"),
    path("me/availability/", MyAvailabilityView.as_view(), name="me-availability"),
    path("me/roster/", MyRosterView.as_view(), name="me-roster"),
    path("companies/current/", CompanyView.as_view(), name="company-current"),
    path("dashboard/company/", company_dashboard, name="dashboard-company"),
    path("dashboard/clients/<uuid:client_id>/", client_dashboard, name="dashboard-client"),
    path("conflicts/", ConflictListView.as_view(), name="conflicts-list"),
    path("conflicts/status/", ConflictStatusView.as_view(), name="conflicts-status"),
    path("", include(router.urls)),
]
