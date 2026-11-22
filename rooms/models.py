from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal

from accounts.storage import private_document_storage
from accounts.validators import validate_verification_document


class Property(models.Model):
    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    class OwnershipType(models.TextChoices):
        OWNER = "OWNER", "Owner"
        MANAGER = "MANAGER", "Authorized manager"

    landlord = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="properties",
        limit_choices_to={"role": "LANDLORD"},
    )
    property_name = models.CharField(max_length=255)
    location = models.CharField(max_length=255)
    description = models.TextField()
    ownership_type = models.CharField(
        max_length=10,
        choices=OwnershipType.choices,
        default=OwnershipType.OWNER,
    )
    ownership_document = models.FileField(
        upload_to="property-verification/ownership/",
        storage=private_document_storage,
        validators=(validate_verification_document,),
        blank=True,
    )
    management_authorization_document = models.FileField(
        upload_to="property-verification/management/",
        storage=private_document_storage,
        validators=(validate_verification_document,),
        blank=True,
    )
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


class PropertyApprovalDecision(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.PROTECT,
        related_name="approval_decisions",
    )
    status = models.CharField(
        max_length=10,
        choices=Property.ApprovalStatus.choices,
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="property_approval_decisions",
    )
    decided_at = models.DateTimeField(auto_now_add=True)
    rejection_reason = models.TextField(blank=True)

    class Meta:
        ordering = ("-decided_at", "-pk")

    def __str__(self):
        return "{} - {}".format(self.property, self.get_status_display())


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
    rent_due_day = models.PositiveSmallIntegerField(
        default=1,
        validators=(MinValueValidator(1), MaxValueValidator(28)),
    )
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
            models.CheckConstraint(
                check=models.Q(monthly_rent__gt=0),
                name="room_monthly_rent_positive",
            ),
            models.CheckConstraint(
                check=models.Q(rent_due_day__gte=1, rent_due_day__lte=28),
                name="room_rent_due_day_valid",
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

def default_move_in_deadline():
    return timezone.localdate() + timedelta(days=7)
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
    released_at = models.DateTimeField(null=True, blank=True)
    release_reason = models.TextField(blank=True)

    move_in_deadline = models.DateField(
        default=default_move_in_deadline,
        null=True,
        blank=True,
    )
    
    @property
    def is_overdue(self):
        has_pending_cancellation = self.cancellation_requests.filter(
            status="PENDING"
        ).exists()

        return (
            self.active_student_id is not None
            and self.move_in_date is None
            and self.released_at is None
            and not has_pending_cancellation
            and self.move_in_deadline is not None
            and timezone.localdate() > self.move_in_deadline
        )

    def __str__(self):
        return "{} - {}".format(self.student, self.room)


class MaintenanceTicket(models.Model):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        RESOLVED = "RESOLVED", "Resolved"

    allocation = models.ForeignKey(
        Allocation,
        on_delete=models.PROTECT,
        related_name="maintenance_tickets",
    )
    subject = models.CharField(max_length=255)
    description = models.TextField()
    status = models.CharField(
        max_length=11,
        choices=Status.choices,
        default=Status.OPEN,
    )
    landlord_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)

    def clean(self):
        super().clean()
        errors = {}
        if self.subject and not self.subject.strip():
            errors["subject"] = "Subject cannot contain only whitespace."
        if self.description and not self.description.strip():
            errors["description"] = (
                "Description cannot contain only whitespace."
            )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return "{} ({})".format(self.subject, self.get_status_display())


class Notice(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="notices",
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    publication_date = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ("-publication_date", "-pk")

    def clean(self):
        super().clean()
        errors = {}
        if self.title and not self.title.strip():
            errors["title"] = "Title cannot contain only whitespace."
        if self.message and not self.message.strip():
            errors["message"] = "Message cannot contain only whitespace."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return "{} - {}".format(self.property.property_name, self.title)


class Feedback(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="feedback",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="property_feedback",
        limit_choices_to={"role": "STUDENT"},
    )
    rating = models.PositiveSmallIntegerField(
        validators=(MinValueValidator(1), MaxValueValidator(5)),
    )
    comments = models.TextField()
    landlord_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("student", "property"),
                name="unique_feedback_per_student_property",
            ),
            models.CheckConstraint(
                check=models.Q(rating__gte=1, rating__lte=5),
                name="feedback_rating_between_1_and_5",
            ),
        )

    def clean(self):
        super().clean()
        if self.comments and not self.comments.strip():
            raise ValidationError(
                {"comments": "Comments cannot contain only whitespace."}
            )

    def __str__(self):
        return "{} - {} ({}/5)".format(
            self.student,
            self.property.property_name,
            self.rating,
        )


class AllocationCancellation(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    allocation = models.ForeignKey(
        Allocation,
        on_delete=models.PROTECT,
        related_name="cancellation_requests",
    )
    reason = models.TextField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    landlord_response = models.TextField(blank=True)

    class Meta:
        ordering = ("-requested_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("allocation",),
                condition=models.Q(status="PENDING"),
                name="unique_pending_cancellation_per_allocation",
            ),
        )

    def __str__(self):
        return "{} - {}".format(
            self.allocation.student,
            self.get_status_display(),
        )


class RentCharge(models.Model):
    allocation = models.ForeignKey(
        Allocation,
        on_delete=models.PROTECT,
        related_name="rent_charges",
    )
    billing_month = models.DateField()
    amount_due = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=(MinValueValidator(Decimal("0.01")),),
    )
    due_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-billing_month", "-pk")
        constraints = (
            models.UniqueConstraint(
                fields=("allocation", "billing_month"),
                name="unique_rent_charge_per_allocation_month",
            ),
            models.CheckConstraint(
                check=models.Q(amount_due__gt=0),
                name="rent_charge_amount_positive",
            ),
        )

    def __str__(self):
        return "{} - {}".format(self.allocation, self.billing_month)


class RentPayment(models.Model):
    class Method(models.TextChoices):
        MPESA = "MPESA", "M-Pesa"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank transfer"
        CASH = "CASH", "Cash"

    charge = models.ForeignKey(
        RentCharge,
        on_delete=models.PROTECT,
        related_name="payments",
    )
    allocation = models.ForeignKey(
        Allocation,
        on_delete=models.PROTECT,
        related_name="rent_payments",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rent_payments",
        limit_choices_to={"role": "STUDENT"},
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=(MinValueValidator(Decimal("0.01")),),
    )
    payment_date = models.DateField()
    method = models.CharField(max_length=20, choices=Method.choices)
    reference_number = models.CharField(max_length=128, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_rent_payments",
        limit_choices_to={"role": "LANDLORD"},
    )

    class Meta:
        ordering = ("-payment_date", "-recorded_at", "-pk")
        constraints = (
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name="rent_payment_amount_positive",
            ),
        )

    def clean(self):
        super().clean()
        errors = {}
        if (
            self.charge_id
            and self.allocation_id
            and self.charge.allocation_id != self.allocation_id
        ):
            errors["allocation"] = (
                "The allocation must match the rent charge."
            )
        if (
            self.allocation_id
            and self.student_id
            and self.allocation.student_id != self.student_id
        ):
            errors["student"] = (
                "The student must match the allocation."
            )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return "{} - {} ({})".format(
            self.student,
            self.charge.billing_month,
            self.amount,
        )


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    link_url = models.CharField(max_length=500, blank=True, default="")
    notice = models.ForeignKey(
        Notice,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )
    rent_charge = models.ForeignKey(
        RentCharge,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("notice", "recipient"),
                name="unique_notice_notification_per_recipient",
            ),
            models.UniqueConstraint(
                fields=("rent_charge", "recipient"),
                name="unique_rent_notification_per_recipient",
            ),
        )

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
