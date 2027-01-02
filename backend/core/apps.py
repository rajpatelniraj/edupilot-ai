from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out

        from . import sessions

        user_logged_in.connect(
            sessions.on_user_logged_in, dispatch_uid="edupilot_track_login"
        )
        user_logged_out.connect(
            sessions.on_user_logged_out, dispatch_uid="edupilot_track_logout"
        )
