from django.urls import path, re_path
from django.views.generic import TemplateView

from planner import views
from planner.schema import schema

urlpatterns = [
    path("", TemplateView.as_view(template_name="planner/home.html"), name="home"),
    path(
        "api/docs/",
        TemplateView.as_view(template_name="planner/docs.html"),
        name="docs",
    ),
    path("api/schema/", schema, name="schema"),
    path("api/health/", views.health, name="health"),
    path("api/route/", views.route, name="route"),
    re_path(
        r"^api/route/(?P<plan_id>[a-f0-9]{64})/map/$", views.route_map, name="route-map"
    ),
]
