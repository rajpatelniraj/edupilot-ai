from django.contrib import admin

from .models import (
    Answer,
    Attendance,
    Batch,
    Checkout,
    Consent,
    Delivery,
    Event,
    Hit,
    Institute,
    Lesson,
    Member,
    Payment,
    Question,
    Student,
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
    list_display = ("user", "org", "role", "child")
    list_filter = ("role", "org")
    search_fields = ("user__username", "org__name")
    list_select_related = ("user", "org", "child")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "org", "schedule", "teacher")
    list_filter = ("org",)
    search_fields = ("name", "schedule", "org__name")
    list_select_related = ("org", "teacher")
    raw_id_fields = ("org", "teacher")


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "batch", "phone", "fee", "admitted")
    list_filter = ("batch__org", "admitted")
    search_fields = ("name", "phone", "batch__name")
    list_select_related = ("batch", "batch__org")
    raw_id_fields = ("batch",)


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("id", "student", "amount", "method", "by", "created")
    list_filter = ("method", "created", "student__batch__org")
    search_fields = ("student__name", "token", "by__username")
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


@admin.register(Checkout)
class CheckoutAdmin(ReadOnlyAdmin):
    list_display = (
        "id",
        "org",
        "student",
        "plan",
        "amount",
        "status",
        "remote",
        "created",
    )
    list_filter = ("status", "plan", "org")
    search_fields = ("reference", "remote", "org__name", "student__name")
    list_select_related = ("org", "student", "receipt")


@admin.register(Delivery)
class DeliveryAdmin(ReadOnlyAdmin):
    list_display = ("id", "student", "channel", "state", "remote", "created")
    list_filter = ("channel", "state", "created")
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
