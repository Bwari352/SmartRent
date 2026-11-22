from django.core.management.base import BaseCommand
from django.utils import timezone

from rooms.models import Allocation, RentCharge
from rooms.rent_management import (
    ensure_rent_charges,
    notify_overdue_rent_charges,
)


class Command(BaseCommand):
    help = "Create rent charges and notify students about overdue balances."

    def handle(self, *args, **options):
        today = timezone.localdate()
        allocations = Allocation.objects.filter(
            move_in_date__isnull=False,
        ).select_related("student", "room", "room__property")
        charge_count = ensure_rent_charges(allocations, today)
        notification_count = notify_overdue_rent_charges(
            RentCharge.objects.all(),
            today,
        )
        self.stdout.write(
            self.style.SUCCESS(
                "Created {} rent charges; sent {} overdue notifications."
                .format(charge_count, notification_count)
            )
        )
