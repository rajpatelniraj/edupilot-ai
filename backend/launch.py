"""Serve the local workspace and open the appropriate first page when ready."""

import os
import threading
import time
import webbrowser
from urllib.error import URLError
from urllib.request import urlopen
import django
from django.core.management import execute_from_command_line

ADDRESS = "127.0.0.1:8000"


def open_when_ready(page):
    for _ in range(60):
        try:
            with urlopen("http://" + ADDRESS + "/health/", timeout=1) as response:
                if response.read(16) == b"Ready":
                    webbrowser.open("http://" + ADDRESS + page)
                    return
        except (URLError, OSError):
            pass
        time.sleep(0.25)


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "campus.settings")
    django.setup()
    from core.models import Institute

    page = "/login/" if Institute.objects.exists() else "/join/"
    threading.Thread(target=open_when_ready, args=(page,), daemon=True).start()
    execute_from_command_line(["manage.py", "runserver", ADDRESS, "--noreload"])
