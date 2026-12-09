from django.urls import include, path

from actions.api import poll
from visualization.api import activity_feed, pipeline_events_api, pipeline_export_api
from monitoring.api import collect, device_snapshot, events

urlpatterns = [
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("notifications/", include("notifications.urls")),
    path("api/v1/activity/", activity_feed, name="activity_api"),
    path("api/v1/pipeline/events/", pipeline_events_api, name="pipeline_events_api"),
    path("api/v1/pipeline/export/", pipeline_export_api, name="pipeline_export_api"),
    path("api/v1/devices/<uuid:pk>/telemetry/", collect, name="collect_telemetry"),
    path("api/v1/devices/<uuid:pk>/actions/", poll, name="collector_actions"),
    path("api/v1/monitoring/devices/<uuid:pk>/", device_snapshot, name="device_snapshot"),
    path("api/v1/monitoring/events/", events, name="monitoring_events"),
]

handler400 = "core.views.bad_request"
handler403 = "core.views.forbidden"
handler404 = "core.views.not_found"
handler500 = "core.views.server_error"
