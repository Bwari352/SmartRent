from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import Allocation, Notice, Notification, RoomRequest
from .notifications import create_notification


def notify_students_about_notice(notice):
    today = timezone.localdate()
    if notice.publication_date > today:
        return 0

    student_ids = (
        Allocation.objects.filter(
            room__property=notice.property,
            active_student__isnull=False,
            room_request__status=RoomRequest.Status.APPROVED,
            move_in_date__isnull=False,
            move_in_date__lte=today,
            move_out_date__isnull=True,
            released_at__isnull=True,
        )
        .values_list("active_student_id", flat=True)
        .distinct()
    )
    notice_url = "{}#notice-{}".format(
        reverse("student_notice_board"),
        notice.pk,
    )
    message = (
        'A new property notice, "{}", is available on the Notice Board: {}'
    ).format(notice.title, notice_url)
    created_count = 0
    for student in User.objects.filter(pk__in=student_ids):
        if Notification.objects.filter(
            notice=notice,
            recipient=student,
        ).exists():
            continue

        create_notification(
            recipient=student,
            title="New property notice",
            message=message,
            email_subject="New notice for {}".format(
                notice.property.property_name
            ),
            email_message=message,
            notice=notice,
        )
        created_count += 1

    return created_count
