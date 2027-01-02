from django.contrib import admin
from django.contrib.auth.views import (
    LogoutView,
    PasswordChangeView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.urls import path
from django.views.generic import TemplateView

from core import academics, assistant, auth_extras, crm, excel_export, firebase_auth, gateway, operations, sessions
from core import views as v

urlpatterns = [
    path("health/", operations.ready),
    path("billing/action/", operations.action),
    path("hooks/razorpay/<str:scope>/", gateway.webhook),
    path("hooks/twilio/", operations.twilio_webhook, name="twilio_webhook"),
    path("admin/", admin.site.urls),
    path("", v.home),
    path("api/assistant/", assistant.chat, name="assistant_chat"),
    path("privacy/", v.legal, {"slug": "privacy"}, name="privacy"),
    path("terms/", v.legal, {"slug": "terms"}, name="terms"),
    path("refund-policy/", v.legal, {"slug": "refund-policy"}, name="refund_policy"),
    path("contact/", v.legal, {"slug": "contact"}, name="contact"),
    path("robots.txt", v.robots),
    path("sitemap.xml", v.sitemap),
    path("login/", v.SignIn.as_view()),
    path("login/otp/", auth_extras.otp_request, name="otp_request"),
    path("login/otp/verify/", auth_extras.otp_verify, name="otp_verify"),
    path("auth/google/", auth_extras.google_start, name="google_start"),
    path("auth/google/callback/", auth_extras.google_callback, name="google_callback"),
    path("auth/google/unlink/", auth_extras.google_unlink, name="google_unlink"),
    path("auth/firebase/verify/", firebase_auth.firebase_verify, name="firebase_verify"),
    path("auth/firebase/unlink/", firebase_auth.firebase_unlink, name="firebase_unlink"),
    path("join/", v.register),
    path("logout/", LogoutView.as_view()),
    path(
        "password/",
        PasswordChangeView.as_view(
            template_name="auth.html", success_url="/", extra_context={"change": True}
        ),
    ),
    path("sessions/", sessions.active_sessions, name="active_sessions"),
    path("sessions/<int:pk>/revoke/", sessions.revoke_session, name="revoke_session"),
    path("sessions/logout-all/", sessions.logout_all_sessions, name="logout_all_sessions"),
    path(
        "password/reset/",
        PasswordResetView.as_view(
            template_name="auth_reset.html",
            extra_context={"mode": "request"},
        ),
        name="password_reset",
    ),
    path(
        "password/reset/done/",
        PasswordResetDoneView.as_view(
            template_name="auth_reset.html",
            extra_context={"mode": "done"},
        ),
        name="password_reset_done",
    ),
    path(
        "reset/<uidb64>/<token>/",
        PasswordResetConfirmView.as_view(
            template_name="auth_reset.html",
            extra_context={"mode": "confirm"},
        ),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/",
        PasswordResetCompleteView.as_view(
            template_name="auth_reset.html",
            extra_context={"mode": "complete"},
        ),
        name="password_reset_complete",
    ),
    path("verify-email/otp/", auth_extras.verify_email_otp, name="verify_email_otp"),
    path("verify-email/otp/resend/", auth_extras.resend_verify_otp, name="resend_verify_otp"),
    path("verify-email/send/", v.send_email_verification, name="send_email_verification"),
    path("verify-email/<str:token>/", v.verify_email, name="verify_email"),
    path("receipt/<int:pk>/", v.desk, {"page": "Receipt"}, name="receipt"),
    path("receipt/<int:pk>/void/", academics.void_payment, name="void_payment"),
    path("export/", v.desk, {"page": "Export"}),
    path("export/defaulters/", academics.export_defaulters, name="export_defaulters"),
    path("export/excel/<str:module>/", excel_export.export_excel, name="export_excel"),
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
        "announcement/<int:pk>/edit/",
        academics.edit_announcement,
        name="edit_announcement",
    ),
    path(
        "announcement/<int:pk>/delete/",
        academics.delete_announcement,
        name="delete_announcement",
    ),
    path("assignment/<int:pk>/", academics.assignment_detail, name="assignment_detail"),
    path(
        "assignment/<int:pk>/edit/",
        academics.edit_assignment,
        name="edit_assignment",
    ),
    path("question/<int:pk>/edit/", academics.edit_question, name="edit_question"),
    path("app/Exams/", academics.exams_page, name="exams"),
    path("exam/<int:pk>/", academics.exam_detail, name="exam_detail"),
    path("exam/<int:pk>/edit/", academics.edit_exam, name="edit_exam"),
    path("app/Enquiries/", crm.enquiries_page, name="enquiries"),
    path("enquiry/<int:pk>/edit/", crm.edit_enquiry, name="edit_enquiry"),
    path("enquiry/<int:pk>/convert/", crm.convert_enquiry, name="convert_enquiry"),
    path("ai-draft/<int:pk>/action/", crm.ai_draft_action, name="ai_draft_action"),
    path("ai-draft/<int:pk>/status/", v.ai_draft_status, name="ai_draft_status"),
    path("file/<str:kind>/<int:pk>/", academics.protected_file, name="protected_file"),
    path(
        "sw.js",
        TemplateView.as_view(
            template_name="sw.js", content_type="application/javascript"
        ),
    ),
    path("app/<str:page>/", v.desk),
]
