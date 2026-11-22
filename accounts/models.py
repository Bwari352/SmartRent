from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator

from .storage import private_document_storage
from .validators import validate_verification_document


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
    class ApplicantType(models.TextChoices):
        OWNER = "OWNER", "Property owner"
        MANAGER = "MANAGER", "Authorized property manager"

    class IdentityDocumentType(models.TextChoices):
        NATIONAL_ID = "NATIONAL_ID", "National ID"
        PASSPORT = "PASSPORT", "Passport"

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="landlord_application",
    )
    contact_phone = models.CharField(max_length=20)
    applicant_type = models.CharField(
        max_length=10,
        choices=ApplicantType.choices,
        blank=True,
    )
    identity_document_type = models.CharField(
        max_length=12,
        choices=IdentityDocumentType.choices,
        blank=True,
    )
    identity_number_hash = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        unique=True,
    )
    identity_number_last_four = models.CharField(max_length=4, blank=True)
    identity_document = models.FileField(
        upload_to="landlord-applications/identity/",
        storage=private_document_storage,
        validators=(validate_verification_document,),
        blank=True,
    )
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
