from datetime import timedelta

from django.db import migrations, models
from django.utils import timezone


def populate_move_in_deadlines(apps, schema_editor):
    Allocation = apps.get_model("rooms", "Allocation")

    allocations = Allocation.objects.filter(move_in_deadline__isnull=True)

    for allocation in allocations.iterator():
        allocation.move_in_deadline = (
            timezone.localdate(allocation.allocated_at)
            + timedelta(days=7)
        )
        allocation.save(update_fields=["move_in_deadline"])


class Migration(migrations.Migration):

    dependencies = [
        (
            "rooms",
            "0008_allocation_release_reason_allocation_released_at_and_more",
        ),
    ]

    operations = [
        migrations.AddField(
            model_name="allocation",
            name="move_in_deadline",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(
            populate_move_in_deadlines,
            migrations.RunPython.noop,
        ),
    ]