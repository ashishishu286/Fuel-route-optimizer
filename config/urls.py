from django.urls import path, re_path

from planner import views

urlpatterns = [
    path("api/health/", views.health, name="health"),
    path("api/route/", views.route, name="route"),
    re_path(
        r"^api/route/(?P<plan_id>[a-f0-9]{64})/map/$", views.route_map, name="route-map"
    ),
]
