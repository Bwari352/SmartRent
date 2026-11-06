from django import forms
from django.contrib import messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import (
    AuthenticationForm,
    UserCreationForm,
)
from django.contrib.auth.views import LogoutView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_protect

from .forms import StudentProfileForm
from .models import ApprovalStatus, LandlordApplication, StudentProfile, User


def validate_landlord_approval(user):
    if user.role != User.Role.LANDLORD:
        return

    if user.approval_status == ApprovalStatus.PENDING:
        raise ValidationError(
            "Your landlord application is awaiting administrator approval.",
            code="landlord_pending",
        )
    if user.approval_status == ApprovalStatus.REJECTED:
        raise ValidationError(
            "Your landlord application was rejected. Please contact the "
            "administrator for more information.",
            code="landlord_rejected",
        )
    if user.approval_status != ApprovalStatus.APPROVED:
        raise ValidationError(
            "Your landlord account is not approved to access SmartRent.",
            code="landlord_not_approved",
        )


class SmartRentAuthenticationForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        validate_landlord_approval(user)


class SmartRentAdminAuthenticationForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        validate_landlord_approval(user)


class StudentRegistrationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.STUDENT
        if commit:
            with transaction.atomic():
                user.save()
                self.save_m2m()
                StudentProfile.objects.get_or_create(user=user)
        return user


class LandlordRegistrationForm(UserCreationForm):
    property_name = forms.CharField(max_length=255)
    property_location = forms.CharField(max_length=255)
    contact_phone = forms.CharField(max_length=20)
    property_description = forms.CharField(widget=forms.Textarea)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.LANDLORD
        user.approval_status = ApprovalStatus.PENDING
        if commit:
            user.save()
            self.save_m2m()
        return user


@csrf_protect
def register(request):
    if request.method == "POST":
        form = StudentRegistrationForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("login")
    else:
        form = StudentRegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


@csrf_protect
def landlord_register(request):
    if request.method == "POST":
        form = LandlordRegistrationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save()
                LandlordApplication.objects.create(
                    user=user,
                    property_name=form.cleaned_data["property_name"],
                    property_location=form.cleaned_data["property_location"],
                    contact_phone=form.cleaned_data["contact_phone"],
                    property_description=form.cleaned_data["property_description"],
                )
            messages.success(
                request,
                "Your landlord application has been submitted and is awaiting "
                "administrator approval.",
            )
            return redirect("login")
    else:
        form = LandlordRegistrationForm()

    return render(request, "accounts/landlord_register.html", {"form": form})


@login_required
def home(request):
    user = request.user
    if user.role == User.Role.ADMINISTRATOR:
        return redirect("administrator_dashboard")
    if user.role == User.Role.LANDLORD:
        unapproved_response = _unapproved_landlord_response(request)
        if unapproved_response:
            return unapproved_response
        return redirect("landlord_dashboard")
    if user.role == User.Role.STUDENT:
        return redirect("student_dashboard")

    raise PermissionDenied("You do not have access to a SmartRent dashboard.")


def _unapproved_landlord_response(request):
    if request.user.approval_status == ApprovalStatus.APPROVED:
        return None

    if request.user.approval_status == ApprovalStatus.PENDING:
        message = "Your landlord application is awaiting administrator approval."
    elif request.user.approval_status == ApprovalStatus.REJECTED:
        message = (
            "Your landlord application was rejected. Please contact the "
            "administrator for more information."
        )
    else:
        message = "Your landlord account is not approved to access SmartRent."

    logout(request)
    messages.error(request, message)
    return redirect("login")


@login_required
def landlord_dashboard(request):
    if request.user.role != User.Role.LANDLORD:
        raise PermissionDenied("Landlord access is required.")

    unapproved_response = _unapproved_landlord_response(request)
    if unapproved_response:
        return unapproved_response

    return render(request, "accounts/landlord_dashboard.html")


@login_required
def student_dashboard(request):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    return render(request, "accounts/student_dashboard.html")


@login_required
def student_profile(request):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    profile, _ = StudentProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        form = StudentProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Your student profile has been updated.")
            return redirect("student_profile")
    else:
        form = StudentProfileForm(instance=profile)

    return render(
        request,
        "accounts/student_profile.html",
        {"form": form, "profile": profile},
    )


@login_required
def administrator_dashboard(request):
    if request.user.role != User.Role.ADMINISTRATOR:
        raise PermissionDenied("Administrator access is required.")

    return render(
        request,
        "accounts/administrator_dashboard.html",
        {
            "pending_application_count": LandlordApplication.objects.filter(
                user__approval_status=ApprovalStatus.PENDING
            ).count(),
            "recent_applications": LandlordApplication.objects.select_related(
                "user"
            ).order_by("-application_date")[:5],
            "can_review_applications": (
                request.user.is_staff
                and request.user.has_perm("accounts.change_landlordapplication")
            ),
            "can_manage_student_records": (
                request.user.is_staff
                and request.user.role == User.Role.ADMINISTRATOR
                and (
                    request.user.has_perm("accounts.view_studentprofile")
                    or request.user.has_perm("accounts.change_studentprofile")
                )
            ),
        },
    )


class PostOnlyLogoutView(LogoutView):
    http_method_names = ["post", "options"]
