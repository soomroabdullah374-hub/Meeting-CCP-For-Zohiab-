from django.http import JsonResponse
from django.urls import include, path
from rest_framework.routers import SimpleRouter

from accounts import views as accounts
from agents import views as agents
from meetings import views as meetings
from usage import views as usage

router = SimpleRouter(trailing_slash=False)
router.register("meetings", meetings.MeetingViewSet, "meeting")
admin = SimpleRouter(trailing_slash=False)
admin.register("agents", agents.AgentAdmin, "admin-agent")
admin.register("users", accounts.UserAdmin, "admin-user")
admin.register("invites", accounts.InviteAdmin, "admin-invite")
admin.register("demos", agents.DemoAdmin, "admin-demo")
admin.register("sites", agents.SiteAdmin, "admin-site")
admin.register("wake-variants", agents.VariantAdmin, "admin-variant")

api = [
    path("health", lambda request: JsonResponse({"ok": True})),
    path("auth/config", accounts.config),
    path("auth/google", accounts.google),
    path("auth/dev-email", accounts.dev_email),
    path("auth/logout", accounts.sign_out),
    path("me", accounts.me),
    path("agents", agents.choices),
    path("forecast", meetings.forecast_preview),
    path("notes/<int:pk>", meetings.note),
    path("invite/<str:code>", meetings.invite),
    path("invite/<str:code>/join", meetings.invite_join),
    path("admin/dashboard", usage.dashboard),
    path("admin/usage", usage.usage),
    path("admin/budget", usage.budget_view),
    path("admin/audit", usage.audit),
    path("admin/egress", usage.egress),
    path("admin/settings", usage.panel_settings),
    path("admin/", include(admin.urls)),
    path("", include(router.urls)),
]
urlpatterns = [path("api/", include(api))]
