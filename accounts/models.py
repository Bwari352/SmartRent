from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator


class ApprovalStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMINISTRATOR = "ADMINISTRATOR", "Administrator"
        LANDLORD = "LANDLORD", "Landlord"
        STUDENT = "STUDENT", "Student"

    email = models.EmailField(unique=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STUDENT,
    )
    approval_status = models.CharField(
        max_length=10,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.APPROVED,
    )


class LandlordApplication(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="landlord_application",
    )
    property_name = models.CharField(max_length=255)
    property_location = models.CharField(max_length=255)
    contact_phone = models.CharField(max_length=20)
    property_description = models.TextField()
    application_date = models.DateTimeField(auto_now_add=True)


class StudentProfile(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    student_number = models.CharField(
        max_length=50,
        unique=True,
        blank=True,
        null=True,
    )
    contact_phone = models.CharField(max_length=20, blank=True)
    programme = models.CharField(max_length=255, blank=True)
    year_of_study = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=(MinValueValidator(1),),
    )
