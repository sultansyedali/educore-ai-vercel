"""Subscription expiry + reminder logic (Super Head = Ali).

Honest email state: a reminder is only marked "sent" when an SMTP provider
is configured via environment (EMAIL_HOST etc.) and Django's send_mail
succeeds. Otherwise the record stays "queued" with a clear note — the UI
never claims an email went out when it did not.
"""
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from . import models as m


def current_subscription(tenant):
    if tenant is None:
        return None
    return (m.Subscription.objects.filter(tenant=tenant, is_deleted=False)
            .order_by("-end_date", "-id").first())


def reminder_text(sub):
    days = sub.days_remaining
    if days < 0:
        when = f"expired on {sub.end_date:%d %B %Y}"
    elif days == 0:
        when = f"expires today, {sub.end_date:%d %B %Y}"
    elif days == 1:
        when = f"expires tomorrow, {sub.end_date:%d %B %Y}"
    else:
        when = f"expires on {sub.end_date:%d %B %Y} ({days} days remaining)"
    subject = f"EduCore AI Subscription Reminder — {sub.tenant.name}"
    body = (
        f"Assalam o Alaikum,\n\n"
        f"This is a reminder from EduCore AI. The {sub.plan_name} subscription for "
        f"{sub.tenant.name} {when}.\n\n"
        f"Subscription period: {sub.start_date:%d %B %Y} to {sub.end_date:%d %B %Y}\n"
        f"Amount due: {sub.currency} {sub.amount:,.2f}\n\n"
        f"Please pay your dues to renew your subscription and avoid any interruption "
        f"to your institution's EduCore AI portal.\n\n"
        f"Thank you,\nEduCore AI Team"
    )
    return subject, body


def email_configured():
    return bool(getattr(settings, "EMAIL_HOST", ""))


def dispatch_reminder(reminder):
    """Try to actually send; otherwise keep it honestly queued."""
    if reminder.status == "sent":
        return reminder
    if not reminder.recipient:
        reminder.status = "queued"
        reminder.provider_note = "No contact email on the subscription — add one, then send again."
        reminder.save(update_fields=["status", "provider_note"])
        return reminder
    if not email_configured():
        reminder.status = "queued"
        reminder.provider_note = ("Email provider not configured yet (EMAIL_HOST env). "
                                  "Reminder is queued and will go out once email is connected.")
        reminder.save(update_fields=["status", "provider_note"])
        return reminder
    try:
        send_mail(reminder.subject, reminder.body,
                  getattr(settings, "DEFAULT_FROM_EMAIL", None) or "EduCore AI <no-reply@educore.local>",
                  [reminder.recipient], fail_silently=False)
    except Exception as exc:  # provider error — record it, never fake success
        reminder.status = "failed"
        reminder.provider_note = f"Email provider error: {exc}"[:255]
        reminder.save(update_fields=["status", "provider_note"])
        return reminder
    reminder.status = "sent"
    reminder.sent_at = timezone.now()
    reminder.provider_note = "Sent via configured email provider."
    reminder.save(update_fields=["status", "sent_at", "provider_note"])
    return reminder


def create_reminder(sub, kind="manual", actor=None, scheduled_for=None):
    subject, body = reminder_text(sub)
    reminder = m.SubscriptionReminder.objects.create(
        tenant=sub.tenant, subscription=sub, kind=kind,
        recipient=sub.contact_email or "", subject=subject, body=body,
        scheduled_for=scheduled_for or timezone.localdate(),
        created_by=actor if getattr(actor, "is_authenticated", False) else None)
    dispatch_reminder(reminder)
    m.AuditEvent.log(sub.tenant, actor, f"subscription.reminder.{kind}", reminder)
    return reminder


def ensure_auto_reminders(today=None, actor=None):
    """Create (once) the 1-day-before and expiry-day reminders that are due.

    Safe to call repeatedly: dedupe_key makes each auto reminder unique per
    subscription. Called from the Super Head dashboard/subscriptions page
    (check-on-visit) and from the send_subscription_reminders command
    (cron-friendly). Returns the list of newly created reminders.
    """
    today = today or timezone.localdate()
    created = []
    subs = (m.Subscription.objects.filter(is_deleted=False, tenant__is_deleted=False)
            .select_related("tenant"))
    for sub in subs:
        for kind, due_day in (("auto_day_before", sub.end_date - timedelta(days=1)),
                              ("auto_expiry_day", sub.end_date)):
            if due_day != today:
                continue
            key = f"sub{sub.pk}:{kind}:{sub.end_date.isoformat()}"
            if m.SubscriptionReminder.objects.filter(dedupe_key=key).exists():
                continue
            subject, body = reminder_text(sub)
            reminder = m.SubscriptionReminder.objects.create(
                tenant=sub.tenant, subscription=sub, kind=kind,
                recipient=sub.contact_email or "", subject=subject, body=body,
                scheduled_for=due_day, dedupe_key=key,
                created_by=actor if getattr(actor, "is_authenticated", False) else None)
            dispatch_reminder(reminder)
            m.AuditEvent.log(sub.tenant, actor, f"subscription.reminder.{kind}", reminder)
            created.append(reminder)
    return created


def expiring_or_expired(within_days=7):
    """Current subscription per institution that needs Super Head attention."""
    today = timezone.localdate()
    rows = []
    for tenant in m.Tenant.objects.filter(is_deleted=False).order_by("name"):
        sub = current_subscription(tenant)
        if sub is not None and sub.days_remaining <= within_days:
            rows.append(sub)
    rows.sort(key=lambda s: s.days_remaining)
    return rows
