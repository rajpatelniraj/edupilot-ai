from django.contrib import admin
from django.contrib.auth.views import LogoutView, PasswordChangeView
from django.urls import path
from django.views.generic import TemplateView

from core import academics, crm, gateway, operations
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
    path("receipt/<int:pk>/void/", academics.void_payment, name="void_payment"),
    path("export/", v.desk, {"page": "Export"}),
    path("student/<int:pk>/", academics.student_detail, name="student_detail"),
    path("student/<int:pk>/edit/", crm.edit_student, name="edit_student"),
    path(
        "student/<int:pk>/id-card/",
        academics.student_print,
        {"kind": "id-card"},
        name="student_id_card",
    ),
    path(
        "student/<int:pk>/report/",
        academics.student_print,
        {"kind": "report"},
        name="student_report",
    ),
    path("students/import/", crm.import_students, name="import_students"),
    path("students/template/", crm.csv_template, name="csv_template"),
    path("batch/<int:pk>/edit/", crm.edit_batch, name="edit_batch"),
    path("schedule/save/", crm.add_schedule_slot, name="schedule_save"),
    path("holiday/save/", crm.manage_holiday, name="holiday_save"),
    path("account/<int:pk>/", crm.manage_account, name="manage_account"),
    path("lesson/<int:pk>/edit/", academics.edit_lesson, name="edit_lesson"),
    path(
        "announcement/<int:pk>/delete/",
        academics.delete_announcement,
        name="delete_announcement",
    ),
    path("assignment/<int:pk>/", academics.assignment_detail, name="assignment_detail"),
    path("question/<int:pk>/edit/", academics.edit_question, name="edit_question"),
    path("app/Exams/", academics.exams_page, name="exams"),
    path("exam/<int:pk>/", academics.exam_detail, name="exam_detail"),
    path("app/Enquiries/", crm.enquiries_page, name="enquiries"),
    path("enquiry/<int:pk>/convert/", crm.convert_enquiry, name="convert_enquiry"),
    path("ai-draft/<int:pk>/action/", crm.ai_draft_action, name="ai_draft_action"),
    path("file/<str:kind>/<int:pk>/", academics.protected_file, name="protected_file"),
    path(
        "sw.js",
        TemplateView.as_view(
            template_name="sw.js", content_type="application/javascript"
        ),
    ),
    path("app/<str:page>/", v.desk),
]
