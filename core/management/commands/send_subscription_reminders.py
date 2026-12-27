"""Cron-friendly: create + dispatch due subscription expiry reminders.

Run daily (e.g. cron / scheduled job):
    python manage.py send_subscription_reminders

Creates the 1-day-before and expiry-day reminder records (once each).
Email only actually sends when EMAIL_HOST is configured; otherwise the
records stay honestly "queued".
"""
from django.core.management.base import BaseCommand

from core.subscriptions import ensure_auto_reminders


class Command(BaseCommand):
    help = "Create and dispatch due subscription expiry reminders (1 day before + expiry day)."

    def handle(self, *args, **options):
        created = ensure_auto_reminders()
        for r in created:
            self.stdout.write(f"{r.tenant.name}: {r.kind} -> {r.status} ({r.provider_note})")
        self.stdout.write(self.style.SUCCESS(f"{len(created)} new reminder(s) created."))
