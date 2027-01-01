from django.contrib import admin
from django.contrib.auth.views import LogoutView, PasswordChangeView
from django.urls import path
from django.views.generic import TemplateView

from core import gateway, operations
from core import views as v

urlpatterns = [
    path("health/", operations.ready),
    path("billing/action/", operations.action),
    path("hooks/razorpay/<str:scope>/", gateway.webhook),
    path("admin/", admin.site.urls),
    path("", v.home),
    path("privacy/", v.legal, {"slug": "privacy"}, name="privacy"),
    path("terms/", v.legal, {"slug": "terms"}, name="terms"),
    path("refund-policy/", v.legal, {"slug": "refund-policy"}, name="refund_policy"),
    path("contact/", v.legal, {"slug": "contact"}, name="contact"),
    path("robots.txt", v.robots),
    path("sitemap.xml", v.sitemap),
    path("login/", v.SignIn.as_view()),
    path("join/", v.register),
    path("logout/", LogoutView.as_view()),
    path(
        "password/",
        PasswordChangeView.as_view(
            template_name="auth.html", success_url="/", extra_context={"change": True}
        ),
    ),
    path("receipt/<int:pk>/", v.desk, {"page": "Receipt"}, name="receipt"),
    path("export/", v.desk, {"page": "Export"}),
    path(
        "sw.js",
        TemplateView.as_view(
            template_name="sw.js", content_type="application/javascript"
        ),
    ),
    path("app/<str:page>/", v.desk),
]
