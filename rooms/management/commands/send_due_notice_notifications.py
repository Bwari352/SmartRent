from django.core.management.base import BaseCommand
from django.utils import timezone

from rooms.models import Notice
from rooms.notice_notifications import notify_students_about_notice


class Command(BaseCommand):
    help = "Send notifications for published notices not yet delivered."

    def handle(self, *args, **options):
        due_notices = Notice.objects.filter(
            publication_date__lte=timezone.localdate(),
        ).select_related("property")
        notice_count = due_notices.count()
        notification_count = 0

        for notice in due_notices.iterator():
            notification_count += notify_students_about_notice(notice)

        self.stdout.write(
            self.style.SUCCESS(
                "Processed {} due notices; created {} student notifications."
                .format(notice_count, notification_count)
            )
        )
