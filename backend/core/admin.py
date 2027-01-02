from django.contrib import admin

from .models import (
    AIDraft,
    Announcement,
    Answer,
    Assignment,
    Attendance,
    Batch,
    Checkout,
    Consent,
    Delivery,
    EmailOTP,
    Enquiry,
    Event,
    Exam,
    ExamResult,
    GatewayConfig,
    Hit,
    Holiday,
    Installment,
    Institute,
    Lesson,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
    Submission,
    UserSession,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Institute)
class InstituteAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "plan", "enabled")
    list_filter = ("enabled", "plan")
    search_fields = ("name",)


@admin.register(Member)
class Members(ReadOnlyAdmin):
    list_display = ("user", "org", "role", "child", "email_verified")
    list_filter = ("role", "org", "email_verified")
    search_fields = ("user__username", "user__email", "org__name")
    exclude = ("google_sub", "firebase_uid")
    list_select_related = ("user", "org", "child")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(EmailOTP)
class EmailOTPAdmin(ReadOnlyAdmin):
    list_display = ("id", "user", "email", "purpose", "attempts", "used", "expires_at", "created")
    list_filter = ("purpose", "used", "created")
    search_fields = ("user__username", "email")
    exclude = ("code_hash",)


@admin.register(UserSession)
class UserSessionAdmin(ReadOnlyAdmin):
    list_display = ("id", "user", "device", "ip", "created", "last_seen")
    list_filter = ("created", "last_seen")
    search_fields = ("user__username", "device", "ip")
    exclude = ("session_key",)


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "org", "schedule", "teacher")
    list_filter = ("org",)
    search_fields = ("name", "schedule", "org__name")
    list_select_related = ("org", "teacher")
    raw_id_fields = ("org", "teacher")


@admin.register(ScheduleSlot)
class ScheduleSlotAdmin(admin.ModelAdmin):
    list_display = ("id", "batch", "day", "start_time", "end_time", "room")
    list_filter = ("org", "day")
    raw_id_fields = ("org", "batch")


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ("id", "org", "day", "title")
    list_filter = ("org", "day")
    search_fields = ("title",)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "batch", "phone", "fee", "discount", "archived", "admitted")
    list_filter = ("batch__org", "archived", "admitted")
    search_fields = ("name", "phone", "parent_name", "batch__name")
    list_select_related = ("batch", "batch__org")
    raw_id_fields = ("batch",)


@admin.register(Installment)
class InstallmentAdmin(admin.ModelAdmin):
    list_display = ("id", "student", "title", "amount", "due_date")
    list_filter = ("due_date", "student__batch__org")
    search_fields = ("student__name", "title")
    raw_id_fields = ("student",)


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("id", "invoice_no", "student", "amount", "method", "voided", "by", "created")
    list_filter = ("method", "voided", "created", "student__batch__org")
    search_fields = ("invoice_no", "student__name", "token", "by__username")
    list_select_related = ("student", "by")


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("id", "student", "day", "present")
    list_filter = ("present", "day", "student__batch__org")
    search_fields = ("student__name",)
    list_select_related = ("student",)
    raw_id_fields = ("student",)


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "batch", "created")
    list_filter = ("batch__org", "created")
    search_fields = ("title", "notes", "batch__name")
    list_select_related = ("batch",)
    raw_id_fields = ("batch",)


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "org", "batch", "pinned", "created")
    list_filter = ("org", "pinned", "created")
    search_fields = ("title", "body")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "batch", "due_date", "created")
    list_filter = ("batch__org", "due_date")
    search_fields = ("title",)


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "assignment", "student", "grade", "submitted_at")
    list_filter = ("assignment__batch__org",)
    search_fields = ("student__name", "assignment__title")


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("id", "topic", "batch", "key")
    list_filter = ("key", "batch__org")
    search_fields = ("topic", "prompt", "batch__name")
    list_select_related = ("batch",)
    raw_id_fields = ("batch",)


@admin.register(Answer)
class AnswerAdmin(ReadOnlyAdmin):
    list_display = ("id", "student", "question", "choice")
    list_filter = ("choice", "student__batch__org")
    search_fields = ("student__name", "question__topic")
    list_select_related = ("student", "question")


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "batch", "kind", "exam_date", "total_marks", "published")
    list_filter = ("org", "kind", "published")
    search_fields = ("title", "subject")


@admin.register(ExamResult)
class ExamResultAdmin(admin.ModelAdmin):
    list_display = ("id", "exam", "student", "marks", "submitted_at")
    list_filter = ("exam__org",)
    search_fields = ("student__name", "exam__title")


@admin.register(Enquiry)
class EnquiryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "phone", "org", "status", "follow_up_date")
    list_filter = ("org", "status")
    search_fields = ("name", "phone", "parent_name")


@admin.register(GatewayConfig)
class GatewayConfigAdmin(ReadOnlyAdmin):
    list_display = ("id", "org", "key_id_masked", "is_complete", "updated_at")
    exclude = ("key_secret_enc", "webhook_secret_enc")
    search_fields = ("org__name", "key_id")


@admin.register(AIDraft)
class AIDraftAdmin(ReadOnlyAdmin):
    list_display = ("id", "org", "batch", "task", "language", "status", "by", "created")
    list_filter = ("org", "task", "language", "status")
    search_fields = ("output", "source_text")


@admin.register(Checkout)
class CheckoutAdmin(ReadOnlyAdmin):
    list_display = ("id", "org", "student", "plan", "amount", "status", "remote", "created")
    list_filter = ("status", "plan", "org")
    search_fields = ("reference", "remote", "org__name", "student__name")
    list_select_related = ("org", "student", "receipt")


@admin.register(Delivery)
class DeliveryAdmin(ReadOnlyAdmin):
    list_display = ("id", "student", "channel", "kind", "state", "remote", "created")
    list_filter = ("channel", "kind", "state", "created")
    search_fields = ("student__name", "remote", "token")
    list_select_related = ("student", "actor")


@admin.register(Consent)
class ConsentAdmin(ReadOnlyAdmin):
    list_display = ("id", "student", "channel", "allowed", "phone", "created")
    list_filter = ("channel", "allowed", "created")
    search_fields = ("student__name", "phone")
    list_select_related = ("student", "actor")


@admin.register(Event)
class EventAdmin(ReadOnlyAdmin):
    list_display = ("id", "org", "label", "actor", "created")
    list_filter = ("org", "created")
    search_fields = ("label", "org__name", "actor__username")
    list_select_related = ("org", "actor")


@admin.register(Hit)
class HitAdmin(ReadOnlyAdmin):
    list_display = ("id", "key", "time")
    list_filter = ("time",)
    search_fields = ("key",)


admin.site.site_header = "EduPilot • Platform"
admin.site.site_title = "EduPilot AI Admin"
admin.site.index_title = "Platform Administration"
