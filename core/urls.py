"""URL patterns for the core application."""

from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("healthz/", views.healthz, name="healthz"),
    path("", views.frontend, name="frontend"),
]
