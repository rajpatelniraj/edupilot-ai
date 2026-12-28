from django.contrib import admin

from .models import Institute, Member

admin.site.register(Institute)


@admin.register(Member)
class Members(admin.ModelAdmin):
    list_display = ("user", "org", "role")

    def has_change_permission(self, *args):
        return False

    def has_add_permission(self, *args):
        return False


admin.site.site_header = "EduPilot • Platform"
