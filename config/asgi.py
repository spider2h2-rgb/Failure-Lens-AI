import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_application = get_asgi_application()

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.urls import path

from visualization.consumers import ActivityConsumer, PipelineConsumer
from monitoring.consumers import TelemetryConsumer

application = ProtocolTypeRouter({
    "http": django_application,
    "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter([
        path("ws/activity/", ActivityConsumer.as_asgi()),
        path("ws/pipeline/", PipelineConsumer.as_asgi()),
        path("ws/monitoring/<uuid:pk>/", TelemetryConsumer.as_asgi()),
    ]))),
})
