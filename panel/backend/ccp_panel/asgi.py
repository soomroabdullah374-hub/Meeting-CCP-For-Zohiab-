import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ccp_panel.settings")
django_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import OriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402
from django.urls import path  # noqa: E402

from live.consumers import MeetingConsumer  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_app,
        "websocket": OriginValidator(
            AuthMiddlewareStack(
                URLRouter([path("ws/meetings/<int:meeting_id>", MeetingConsumer.as_asgi())])
            ),
            [settings.PANEL_URL],
        ),
    }
)
