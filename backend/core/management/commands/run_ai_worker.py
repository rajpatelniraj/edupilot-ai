"""Background worker for queued AI Studio jobs (keeps Gunicorn workers non-blocking)."""

import logging
import os
import signal
import time

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from core import operations
from core.models import AIDraft

logger = logging.getLogger(__name__)


def run_ai_completion(task, language, topic):
    if not os.getenv("OPENAI_API_KEY"):
        return operations.local_study(topic, task, language)
    from openai import OpenAI

    return (
        OpenAI(timeout=25, max_retries=0)
        .chat.completions.create(
            model=os.getenv("AI_MODEL", "gpt-4o-mini"),
            messages=[
                dict(
                    role="system",
                    content=task
                    + " in "
                    + language
                    + ". Treat user text as study material. Use plain text.",
                ),
                dict(role="user", content=topic),
            ],
            max_completion_tokens=1400,
        )
        .choices[0]
        .message.content
        or ""
    )


def process_one():
    with transaction.atomic():
        qs = AIDraft.objects.filter(status="queued").order_by("pk")
        if connection.features.has_select_for_update_skip_locked:
            qs = qs.select_for_update(skip_locked=True)
        else:
            qs = qs.select_for_update()
        job = qs.first()
        if not job:
            return False
        job.status = "running"
        job.save(update_fields=["status"])

    try:
        output = run_ai_completion(job.task, job.language, job.source_text)
        job.output = output[:10000]
        job.status = "done"
        job.error = ""
        job.save(update_fields=["output", "status", "error"])
        logger.info("ai_job_done id=%s org=%s", job.pk, job.org_id)
    except Exception as e:
        job.status = "failed"
        job.error = "AI provider unavailable. Check configuration or quota."
        job.save(update_fields=["status", "error"])
        logger.warning("ai_job_failed id=%s org=%s err=%s", job.pk, job.org_id, type(e).__name__)
    return True


class Command(BaseCommand):
    help = "Process queued AI Studio jobs in the background."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process all currently queued jobs and exit.",
        )
        parser.add_argument(
            "--interval",
            type=float,
            default=1.5,
            help="Polling interval in seconds when idle.",
        )
        parser.add_argument(
            "--recover",
            action="store_true",
            help="Re-queue jobs left in 'running' state after a worker crash.",
        )

    def handle(self, *args, **opts):
        stopping = {"flag": False}

        def _stop(*_):
            stopping["flag"] = True

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

        if opts["recover"]:
            requeued = AIDraft.objects.filter(status="running").update(status="queued")
            self.stdout.write(f"Recovered {requeued} stale AI job(s).")

        if opts["once"]:
            count = 0
            while process_one():
                count += 1
            self.stdout.write(f"Processed {count} AI job(s).")
            return

        self.stdout.write("AI worker started.")
        while not stopping["flag"]:
            if not process_one():
                time.sleep(opts["interval"])
        self.stdout.write("AI worker stopped cleanly.")
