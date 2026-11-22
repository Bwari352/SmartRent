import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from .models import Notification


logger = logging.getLogger(__name__)


def create_notification(
    recipient,
    title,
    message,
    email_subject=None,
    email_message=None,
    notice=None,
    link_url=None,
    rent_charge=None,
):
    if notice is not None:
        notification, created = Notification.objects.get_or_create(
            recipient=recipient,
            notice=notice,
            defaults={
                "title": title,
                "message": message,
                "link_url": link_url or "",
            },
        )
    elif rent_charge is not None:
        notification, created = Notification.objects.get_or_create(
            recipient=recipient,
            rent_charge=rent_charge,
            defaults={
                "title": title,
                "message": message,
                "link_url": link_url or "",
            },
        )
    else:
        notification = Notification.objects.create(
            recipient=recipient,
            title=title,
            message=message,
            link_url=link_url or "",
        )
        created = True

    if created and email_subject and email_message:
        transaction.on_commit(
            lambda: _send_email(recipient, email_subject, email_message)
        )

    return notification


def _send_email(recipient, subject, message):
    if not recipient.email:
        logger.warning(
            "SmartRent email not sent: user_id=%s has no email address",
            recipient.pk,
        )
        return

    try:
        send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [recipient.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception(
            "SmartRent email delivery failed for user_id=%s",
            recipient.pk,
        )