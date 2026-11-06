from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Property(models.Model):
    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    landlord = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="properties",
        limit_choices_to={"role": "LANDLORD"},
    )
    property_name = models.CharField(max_length=255)
    location = models.CharField(max_length=255)
    description = models.TextField()
    property_image = models.ImageField(
        upload_to="properties/",
        blank=True,
    )
    approval_status = models.CharField(
        max_length=10,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("property_name",)
        constraints = (
            models.UniqueConstraint(
                fields=("landlord", "property_name", "location"),
                name="unique_property_per_landlord_name_location",
            ),
        )

    def clean(self):
        super().clean()
        if self.landlord_id and self.landlord.role != "LANDLORD":
            raise ValidationError(
                {"landlord": "Only landlord accounts can own properties."}
            )

    def __str__(self):
        return self.property_name


class PropertyImage(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="property_gallery/")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return "Photograph for {}".format(self.property.property_name)


class Room(models.Model):
    class Category(models.TextChoices):
        STANDARD = "STANDARD", "Standard"
        DELUXE = "DELUXE", "Deluxe"

    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        OCCUPIED = "OCCUPIED", "Occupied"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="rooms",
    )
    room_number = models.CharField(max_length=50)
    category = models.CharField(
        max_length=10,
        choices=Category.choices,
    )
    capacity = models.PositiveSmallIntegerField(
        validators=(MinValueValidator(1),),
    )
    monthly_rent = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=11,
        choices=Status.choices,
        default=Status.AVAILABLE,
    )
    room_image = models.ImageField(
        upload_to="rooms/",
        blank=True,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("property__property_name", "room_number")
        constraints = (
            models.UniqueConstraint(
                fields=("property", "room_number"),
                name="unique_room_number_per_property",
            ),
        )

    def __str__(self):
        return "{} - {}".format(self.property.property_name, self.room_number)
    

class RoomRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="room_requests",
        limit_choices_to={"role": "STUDENT"},
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="requests",
    )
    pending_room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    class Meta:
        ordering = ("-submitted_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("student", "pending_room"),
                name="unique_pending_room_request_per_student",
            ),
        )

    def __str__(self):
        return "{} - {} ({})".format(
            self.student,
            self.room,
            self.get_status_display(),
        )


class Allocation(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="room_allocations",
        limit_choices_to={"role": "STUDENT"},
    )
    active_student = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="active_room_allocation",
        null=True,
        blank=True,
        limit_choices_to={"role": "STUDENT"},
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    room_request = models.OneToOneField(
        RoomRequest,
        on_delete=models.PROTECT,
        related_name="allocation",
    )
    allocated_at = models.DateTimeField(auto_now_add=True)
    move_in_date = models.DateField(null=True, blank=True)
    move_out_date = models.DateField(null=True, blank=True)
    move_in_recorded_at = models.DateTimeField(null=True, blank=True)
    move_out_recorded_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return "{} - {}".format(self.student, self.room)


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return "{}: {}".format(self.recipient, self.title)


class PropertyInspection(models.Model):
    class Decision(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="inspections",
    )
    inspector = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="property_inspections",
    )
    inspection_date = models.DateField()

    building_condition = models.BooleanField(null=True, blank=True)
    water_supply = models.BooleanField(null=True, blank=True)
    electricity = models.BooleanField(null=True, blank=True)
    sanitation = models.BooleanField(null=True, blank=True)
    security = models.BooleanField(null=True, blank=True)
    fire_safety = models.BooleanField(null=True, blank=True)

    inspection_notes = models.TextField(blank=True)

    decision = models.CharField(
        max_length=10,
        choices=Decision.choices,
        default=Decision.PENDING,
    )
    rejection_reason = models.TextField(blank=True)

    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="property_inspection_decisions",
        null=True,
        blank=True,
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-inspection_date", "-created_at")

    def __str__(self):
        return "{} - {}".format(
            self.property.property_name,
            self.get_decision_display(),
        )
