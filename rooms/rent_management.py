from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, F, Sum, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from .models import Allocation, Notification, RentCharge
from .notifications import create_notification


def _month_starts(start_date, end_date):
    month = date(start_date.year, start_date.month, 1)
    last_month = date(end_date.year, end_date.month, 1)
    while month <= last_month:
        yield month
        if month.month == 12:
            month = date(month.year + 1, 1, 1)
        else:
            month = date(month.year, month.month + 1, 1)


def ensure_rent_charges(allocations, today=None):
    today = today or timezone.localdate()
    created_count = 0
    with transaction.atomic():
        for allocation in allocations:
            if allocation.move_in_date is None:
                continue
            end_date = allocation.move_out_date or today
            if allocation.released_at and allocation.move_out_date is None:
                end_date = min(
                    end_date,
                    timezone.localtime(allocation.released_at).date(),
                )
            end_date = min(end_date, today)
            if end_date < allocation.move_in_date:
                continue

            for billing_month in _month_starts(
                allocation.move_in_date,
                end_date,
            ):
                due_date = date(
                    billing_month.year,
                    billing_month.month,
                    allocation.room.rent_due_day,
                )
                _, created = RentCharge.objects.get_or_create(
                    allocation=allocation,
                    billing_month=billing_month,
                    defaults={
                        "amount_due": allocation.room.monthly_rent,
                        "due_date": due_date,
                    },
                )
                created_count += int(created)
    return created_count


def annotate_rent_charges(queryset):
    return queryset.annotate(
        amount_paid=Coalesce(
            Sum("payments__amount"),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        ),
    ).annotate(
        balance=F("amount_due") - F("amount_paid"),
    )


def notify_overdue_rent_charges(charges, today=None):
    today = today or timezone.localdate()
    overdue_charges = annotate_rent_charges(
        charges.filter(due_date__lt=today)
    ).filter(balance__gt=0).select_related(
        "allocation",
        "allocation__student",
        "allocation__room",
        "allocation__room__property",
    )
    notifications_created = 0

    for charge in overdue_charges.iterator():
        student = charge.allocation.student
        with transaction.atomic():
            locked_charge = RentCharge.objects.select_for_update().get(
                pk=charge.pk,
            )
            total_paid = locked_charge.payments.aggregate(
                total=Sum("amount", default=Decimal("0.00"))
            )["total"]
            if total_paid >= locked_charge.amount_due:
                continue
            existing_notification = Notification.objects.filter(
                rent_charge=locked_charge,
                recipient=student,
            ).exists()
            if existing_notification:
                continue

            create_notification(
                recipient=student,
                title="Rent payment overdue",
                message=(
                    "Your rent for {} at {} is overdue. Outstanding balance: "
                    "{}."
                ).format(
                    locked_charge.billing_month.strftime("%B %Y"),
                    charge.allocation.room.property.property_name,
                    locked_charge.amount_due - total_paid,
                ),
                link_url="{}#charge-{}".format(
                    reverse("student_rent_dashboard"),
                    locked_charge.pk,
                ),
                rent_charge=locked_charge,
            )
            notifications_created += 1

    return notifications_created
