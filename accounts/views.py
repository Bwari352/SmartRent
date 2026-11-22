from django import forms
from django.contrib.admin.models import CHANGE, LogEntry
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
from django.core.paginator import Paginator
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.urls import reverse
from django.utils import formats, timezone
from decimal import Decimal
from django.core.validators import RegexValidator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST

from .forms import StudentProfileForm
from .models import ApprovalStatus, LandlordApplication, StudentProfile, User
from .validators import (
    hash_identity_number,
    normalize_identity_number,
    validate_verification_document,
)
from rooms.models import (
    Allocation,
    Feedback,
    MaintenanceTicket,
    Notice,
    Property,
    PropertyApprovalDecision,
    RentCharge,
    RentPayment,
    Room,
)


class LandlordRegistrationForm(UserCreationForm):
    first_name = forms.CharField(
        max_length=150,
        label="Legal first name",
        widget=forms.TextInput(attrs={"autocomplete": "given-name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        label="Legal last name",
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    contact_phone = forms.CharField(
        max_length=20,
        validators=(
            RegexValidator(
                regex=r"^\+?[0-9][0-9\s().-]{6,19}$",
                message="Enter a valid contact phone number.",
            ),
        ),
    )
    applicant_type = forms.ChoiceField(
        choices=LandlordApplication.ApplicantType.choices,
        label="Your relationship to the property",
    )
    identity_document_type = forms.ChoiceField(
        choices=LandlordApplication.IdentityDocumentType.choices,
        label="Identity document type",
    )
    identity_document_number = forms.CharField(
        max_length=64,
        label="National ID or passport number",
        validators=(
            RegexValidator(
                regex=r"^[A-Za-z0-9][A-Za-z0-9 /-]{3,63}$",
                message="Enter a valid ID or passport number.",
            ),
        ),
    )
    identity_document = forms.FileField(
        label="Identity document",
        validators=(validate_verification_document,),
        help_text="PDF, JPG, JPEG, or PNG, up to 10 MB.",
        widget=forms.ClearableFileInput(
            attrs={"accept": ".pdf,.jpg,.jpeg,.png"}
        ),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["first_name"].strip()
        user.last_name = self.cleaned_data["last_name"].strip()
        user.role = User.Role.LANDLORD
        user.approval_status = ApprovalStatus.PENDING
        if commit:
            user.save()
            self.save_m2m()
        return user

    def clean_identity_document_number(self):
        identity_number = normalize_identity_number(
            self.cleaned_data["identity_document_number"]
        )
        if LandlordApplication.objects.filter(
            identity_number_hash=hash_identity_number(identity_number),
        ).exists():
            raise forms.ValidationError(
                "An application has already been submitted with this ID or passport number."
            )
        return identity_number


class PropertyApprovalForm(forms.Form):
    status = forms.ChoiceField(
        choices=(
            (Property.ApprovalStatus.APPROVED, "Approve property"),
            (Property.ApprovalStatus.REJECTED, "Reject property"),
        ),
    )
    rejection_reason = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("status") == Property.ApprovalStatus.REJECTED
            and not cleaned_data.get("rejection_reason", "").strip()
        ):
            self.add_error(
                "rejection_reason",
                "A reason is required when rejecting a property.",
            )
        return cleaned_data


class LandlordApplicationDecisionForm(forms.Form):
    status = forms.ChoiceField(
        choices=(
            ("", "Select a decision"),
            (ApprovalStatus.APPROVED, "Approve application"),
            (ApprovalStatus.REJECTED, "Reject application"),
        ),
    )
    reason = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("status") == ApprovalStatus.REJECTED
            and not cleaned_data.get("reason", "").strip()
        ):
            self.add_error("reason", "A reason is required when rejecting an application.")
        return cleaned_data


def _is_smartrent_administrator(user):
    return (
        user.is_authenticated
        and user.is_staff
        and user.role == User.Role.ADMINISTRATOR
    )


def _is_authorized_smartrent_admin(user, permission):
    return (
        _is_smartrent_administrator(user)
        and user.has_perm(permission)
    )


def _has_admin_model_access(user, *permissions):
    return _is_smartrent_administrator(user) and any(
        user.has_perm(permission) for permission in permissions
    )


def _require_admin_model_access(request, *permissions):
    if not _has_admin_model_access(request.user, *permissions):
        raise PermissionDenied(
            "You do not have permission to access this administrator page."
        )


def _administrator_navigation(user):
    links = [
        {
            "label": "Overview",
            "name": "administrator_dashboard",
            "section": "overview",
        },
    ]
    if _has_admin_model_access(
        user,
        "accounts.view_studentprofile",
        "accounts.change_studentprofile",
    ):
        links.append(
            {
                "label": "Students",
                "name": "administrator_students",
                "section": "students",
            }
        )
    if _has_admin_model_access(
        user,
        "accounts.view_user",
        "accounts.change_user",
    ):
        links.append(
            {
                "label": "Landlords",
                "name": "administrator_landlords",
                "section": "landlords",
            }
        )
    if _has_admin_model_access(
        user,
        "accounts.view_landlordapplication",
        "accounts.change_landlordapplication",
    ):
        links.append(
            {
                "label": "Landlord applications",
                "name": "administrator_applications",
                "section": "applications",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_property",
        "rooms.change_property",
    ):
        links.append(
            {
                "label": "Properties",
                "name": "administrator_properties",
                "section": "properties",
            }
        )
    if _has_admin_model_access(user, "rooms.view_room", "rooms.change_room"):
        links.append(
            {
                "label": "Rooms",
                "name": "administrator_rooms",
                "section": "rooms",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_allocation",
        "rooms.change_allocation",
    ):
        links.append(
            {
                "label": "Allocations",
                "name": "administrator_allocations",
                "section": "allocations",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_maintenanceticket",
        "rooms.change_maintenanceticket",
    ):
        links.append(
            {
                "label": "Maintenance",
                "name": "administrator_maintenance",
                "section": "maintenance",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_feedback",
        "rooms.change_feedback",
    ):
        links.append(
            {
                "label": "Feedback",
                "name": "administrator_feedback",
                "section": "feedback",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_notice",
        "rooms.change_notice",
    ):
        links.append(
            {
                "label": "Notices",
                "name": "administrator_notices",
                "section": "notices",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_rentcharge",
        "rooms.change_rentcharge",
    ):
        links.append(
            {
                "label": "Rent charges",
                "name": "administrator_rent_charges",
                "section": "rent_charges",
            }
        )
    if _has_admin_model_access(
        user,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    ):
        links.append(
            {
                "label": "Rent payments",
                "name": "administrator_rent_payments",
                "section": "rent_payments",
            }
        )
    if _can_view_administrator_reports(user):
        links.append(
            {
                "label": "Reports",
                "name": "administrator_reports",
                "section": "reports",
            }
        )
    return [
        dict(link, href=reverse(link["name"]))
        for link in links
    ]


def _administrator_page_links(request, page_obj):
    previous_url = None
    next_url = None
    if page_obj.has_previous():
        query = request.GET.copy()
        query["page"] = page_obj.previous_page_number()
        previous_url = "?{}".format(query.urlencode())
    if page_obj.has_next():
        query = request.GET.copy()
        query["page"] = page_obj.next_page_number()
        next_url = "?{}".format(query.urlencode())
    return previous_url, next_url


def _administrator_list_context(
    request,
    title,
    description,
    section,
    columns,
    rows,
    page_obj,
    filters=(),
):
    previous_url, next_url = _administrator_page_links(request, page_obj)
    return {
        "title": title,
        "description": description,
        "section": section,
        "columns": columns,
        "rows": rows,
        "page_obj": page_obj,
        "filters": filters,
        "search_query": request.GET.get("q", "").strip(),
        "previous_url": previous_url,
        "next_url": next_url,
        "administrator_navigation": _administrator_navigation(request.user),
    }


def _administrator_detail_context(
    request,
    title,
    description,
    section,
    sections,
    back_url,
    **extra_context
):
    context = {
        "title": title,
        "description": description,
        "section": section,
        "sections": sections,
        "back_url": back_url,
        "administrator_navigation": _administrator_navigation(request.user),
    }
    context.update(extra_context)
    return context


def _display_date(value):
    if value is None:
        return "Not recorded"
    return formats.date_format(value, "N j, Y")


def _can_view_administrator_reports(user):
    permission_groups = (
        (
            "accounts.view_user",
            "accounts.change_user",
            "accounts.view_studentprofile",
            "accounts.change_studentprofile",
        ),
        (
            "rooms.view_property",
            "rooms.change_property",
            "rooms.view_room",
            "rooms.change_room",
            "rooms.view_allocation",
            "rooms.change_allocation",
        ),
        (
            "rooms.view_maintenanceticket",
            "rooms.change_maintenanceticket",
        ),
        (
            "rooms.view_rentcharge",
            "rooms.change_rentcharge",
            "rooms.view_rentpayment",
            "rooms.change_rentpayment",
        ),
    )
    return _is_smartrent_administrator(user) and any(
        user.has_perm(permission)
        for group in permission_groups
        for permission in group
    )


def _record_landlord_application_decision(
    application,
    status,
    actor,
    reason="",
):
    application.user.approval_status = status
    application.user.save(update_fields=("approval_status",))

    change_message = "Landlord application status changed to {}.".format(
        status.lower()
    )
    if reason:
        change_message = "{} Reason: {}".format(
            change_message,
            reason.strip(),
        )
    LogEntry.objects.create(
        user=actor,
        content_type=ContentType.objects.get_for_model(
            LandlordApplication
        ),
        object_id=str(application.pk),
        object_repr=(
            application.user.get_full_name()
            or application.user.username
        )[:200],
        action_flag=CHANGE,
        change_message=change_message,
    )


@login_required
def administrator_students(request):
    _require_admin_model_access(
        request,
        "accounts.view_studentprofile",
        "accounts.change_studentprofile",
    )

    query = request.GET.get("q", "").strip()
    active_filter = request.GET.get("active", "")
    students = StudentProfile.objects.filter(
        user__role=User.Role.STUDENT,
    ).select_related("user")
    if query:
        students = students.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(user__email__icontains=query)
            | Q(student_number__icontains=query)
        )
    if active_filter == "active":
        students = students.filter(user__is_active=True)
    elif active_filter == "inactive":
        students = students.filter(user__is_active=False)
    students = students.order_by(
        "user__last_name",
        "user__first_name",
        "user__username",
    )
    page_obj = Paginator(students, 25).get_page(request.GET.get("page"))
    rows = [
        {
            "cells": (
                profile.user.get_full_name() or profile.user.username,
                profile.user.email,
                profile.student_number or "Not assigned",
                profile.programme or "Not provided",
                "Active" if profile.user.is_active else "Inactive",
            ),
            "url": reverse(
                "administrator_student_detail",
                kwargs={"user_id": profile.user_id},
            ),
        }
        for profile in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Students",
            "Search and review registered student accounts and profiles.",
            "students",
            ("Student", "Email", "Student number", "Programme", "Account"),
            rows,
            page_obj,
            filters=(
                {
                    "name": "active",
                    "label": "Account status",
                    "value": active_filter,
                    "options": (
                        ("", "All accounts"),
                        ("active", "Active"),
                        ("inactive", "Inactive"),
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_student_detail(request, user_id):
    _require_admin_model_access(
        request,
        "accounts.view_studentprofile",
        "accounts.change_studentprofile",
    )
    profile = get_object_or_404(
        StudentProfile.objects.select_related("user").filter(
            user__role=User.Role.STUDENT,
        ),
        user_id=user_id,
    )
    student = profile.user
    allocation = (
        Allocation.objects.filter(active_student=student)
        .select_related("room", "room__property")
        .first()
    )
    accommodation = (
        "{} · Room {}".format(
            allocation.room.property.property_name,
            allocation.room.room_number,
        )
        if allocation
        else "No active allocation"
    )
    sections = (
        {
            "title": "Account",
            "items": (
                ("Username", student.username),
                ("Email", student.email),
                ("Account status", "Active" if student.is_active else "Inactive"),
                ("Registered", _display_date(student.date_joined)),
            ),
        },
        {
            "title": "Student profile",
            "items": (
                ("Student number", profile.student_number or "Not assigned"),
                ("Contact phone", profile.contact_phone or "Not provided"),
                ("Programme", profile.programme or "Not provided"),
                (
                    "Year of study",
                    profile.year_of_study or "Not provided",
                ),
            ),
        },
        {
            "title": "Accommodation",
            "items": (
                ("Current allocation", accommodation),
                (
                    "Move-in date",
                    _display_date(allocation.move_in_date)
                    if allocation
                    else "Not applicable",
                ),
            ),
        },
    )
    can_change_user = request.user.has_perm("accounts.change_user")
    return render(
        request,
        "accounts/administrator_detail.html",
        _administrator_detail_context(
            request,
            student.get_full_name() or student.username,
            "Student account and profile information.",
            "students",
            sections,
            reverse("administrator_students"),
            user=student,
            can_change_user=can_change_user,
            status_action=(
                reverse(
                    "administrator_account_activation",
                    kwargs={"user_id": student.pk},
                )
                if can_change_user
                else None
            ),
        ),
    )


@login_required
def administrator_landlords(request):
    _require_admin_model_access(
        request,
        "accounts.view_user",
        "accounts.change_user",
    )

    query = request.GET.get("q", "").strip()
    approval_filter = request.GET.get("approval", "")
    active_filter = request.GET.get("active", "")
    landlords = User.objects.filter(
        role=User.Role.LANDLORD,
    ).annotate(
        property_count=Count("properties", distinct=True),
    )
    if query:
        landlords = landlords.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(username__icontains=query)
            | Q(email__icontains=query)
        )
    if approval_filter in ApprovalStatus.values:
        landlords = landlords.filter(approval_status=approval_filter)
    if active_filter == "active":
        landlords = landlords.filter(is_active=True)
    elif active_filter == "inactive":
        landlords = landlords.filter(is_active=False)
    landlords = landlords.order_by("last_name", "first_name", "username")
    page_obj = Paginator(landlords, 25).get_page(request.GET.get("page"))
    rows = [
        {
            "cells": (
                landlord.get_full_name() or landlord.username,
                landlord.email,
                landlord.get_approval_status_display(),
                "Active" if landlord.is_active else "Inactive",
                landlord.property_count,
            ),
            "url": reverse(
                "administrator_landlord_detail",
                kwargs={"user_id": landlord.pk},
            ),
        }
        for landlord in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Landlords",
            "Search and review landlord accounts and property totals.",
            "landlords",
            ("Landlord", "Email", "Approval", "Account", "Properties"),
            rows,
            page_obj,
            filters=(
                {
                    "name": "approval",
                    "label": "Application status",
                    "value": approval_filter,
                    "options": (
                        ("", "All statuses"),
                        *ApprovalStatus.choices,
                    ),
                },
                {
                    "name": "active",
                    "label": "Account status",
                    "value": active_filter,
                    "options": (
                        ("", "All accounts"),
                        ("active", "Active"),
                        ("inactive", "Inactive"),
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_landlord_detail(request, user_id):
    _require_admin_model_access(
        request,
        "accounts.view_user",
        "accounts.change_user",
    )
    landlord = get_object_or_404(
        User.objects.filter(role=User.Role.LANDLORD),
        pk=user_id,
    )
    sections = [
        {
            "title": "Account",
            "items": (
                ("Username", landlord.username),
                ("Email", landlord.email),
                ("Approval status", landlord.get_approval_status_display()),
                ("Account status", "Active" if landlord.is_active else "Inactive"),
                ("Registered", _display_date(landlord.date_joined)),
            ),
        },
    ]
    if _has_admin_model_access(
        request.user,
        "accounts.view_landlordapplication",
        "accounts.change_landlordapplication",
    ):
        application = getattr(landlord, "landlord_application", None)
        sections.append(
            {
                "title": "Landlord application",
                "items": (
                    ("Submitted", _display_date(application.application_date) if application else "No application"),
                    ("Contact phone", application.contact_phone if application else "Not provided"),
                ),
            }
        )
    if _has_admin_model_access(
        request.user,
        "rooms.view_property",
        "rooms.change_property",
    ):
        properties = landlord.properties.order_by("property_name")
        sections.append(
            {
                "title": "Properties",
                "items": tuple(
                    (
                        property_instance.property_name,
                        "{} · {}".format(
                            property_instance.location,
                            property_instance.get_approval_status_display(),
                        ),
                    )
                    for property_instance in properties
                )
                or (("Properties", "No registered properties"),),
            }
        )
    can_change_user = request.user.has_perm("accounts.change_user")
    return render(
        request,
        "accounts/administrator_detail.html",
        _administrator_detail_context(
            request,
            landlord.get_full_name() or landlord.username,
            "Landlord account and related records.",
            "landlords",
            sections,
            reverse("administrator_landlords"),
            user=landlord,
            can_change_user=can_change_user,
            status_action=(
                reverse(
                    "administrator_account_activation",
                    kwargs={"user_id": landlord.pk},
                )
                if can_change_user
                else None
            ),
        ),
    )


@login_required
@require_POST
def administrator_account_activation(request, user_id):
    _require_admin_model_access(request, "accounts.change_user")
    action = request.POST.get("action")
    if action not in ("activate", "deactivate"):
        raise PermissionDenied("Choose a valid account status action.")

    with transaction.atomic():
        account = get_object_or_404(
            User.objects.select_for_update().filter(
                role__in=(User.Role.STUDENT, User.Role.LANDLORD),
            ),
            pk=user_id,
        )
        account.is_active = action == "activate"
        account.save(update_fields=("is_active",))

    messages.success(
        request,
        "{} account {}.".format(
            account.get_full_name() or account.username,
            "activated" if account.is_active else "deactivated",
        ),
    )
    if account.role == User.Role.STUDENT:
        return redirect("administrator_student_detail", user_id=account.pk)
    return redirect("administrator_landlord_detail", user_id=account.pk)


@login_required
def administrator_applications(request):
    _require_admin_model_access(
        request,
        "accounts.view_landlordapplication",
        "accounts.change_landlordapplication",
    )

    query = request.GET.get("q", "").strip()
    approval_filter = request.GET.get("approval", "")
    applications = LandlordApplication.objects.select_related("user")
    if query:
        applications = applications.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(user__email__icontains=query)
            | Q(contact_phone__icontains=query)
        )
    if approval_filter in ApprovalStatus.values:
        applications = applications.filter(
            user__approval_status=approval_filter,
        )
    applications = applications.order_by("-application_date", "-pk")
    page_obj = Paginator(applications, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                application.user.get_full_name()
                or application.user.username,
                application.user.email,
                application.contact_phone,
                application.get_applicant_type_display()
                or "Not specified",
                application.user.get_approval_status_display(),
                _display_date(application.application_date),
            ),
            "url": reverse(
                "administrator_application_detail",
                kwargs={"application_id": application.pk},
            ),
        }
        for application in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Landlord applications",
            "Review submitted applications and current approval statuses.",
            "applications",
            (
                "Applicant",
                "Email",
                "Contact phone",
                "Relationship",
                "Status",
                "Submitted",
            ),
            rows,
            page_obj,
            filters=(
                {
                    "name": "approval",
                    "label": "Application status",
                    "value": approval_filter,
                    "options": (
                        ("", "All statuses"),
                        *ApprovalStatus.choices,
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_application_detail(request, application_id):
    _require_admin_model_access(
        request,
        "accounts.view_landlordapplication",
        "accounts.change_landlordapplication",
    )
    application = get_object_or_404(
        LandlordApplication.objects.select_related("user"),
        pk=application_id,
    )
    history = (
        LogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(
                LandlordApplication
            ),
            object_id=str(application.pk),
        )
        .select_related("user")
        .order_by("-action_time")
    )
    return render(
        request,
        "accounts/administrator_application_detail.html",
        {
            "application": application,
            "history": history,
            "decision_form": LandlordApplicationDecisionForm(),
            "can_decide": request.user.has_perm(
                "accounts.change_landlordapplication"
            ),
            "administrator_navigation": _administrator_navigation(
                request.user
            ),
        },
    )


@login_required
@require_POST
def administrator_application_decide(request, application_id):
    _require_admin_model_access(
        request,
        "accounts.change_landlordapplication",
    )
    form = LandlordApplicationDecisionForm(request.POST)
    if not form.is_valid():
        application = get_object_or_404(
            LandlordApplication.objects.select_related("user"),
            pk=application_id,
        )
        history = LogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(
                LandlordApplication
            ),
            object_id=str(application.pk),
        ).select_related("user").order_by("-action_time")
        return render(
            request,
            "accounts/administrator_application_detail.html",
            {
                "application": application,
                "history": history,
                "decision_form": form,
                "can_decide": True,
                "administrator_navigation": _administrator_navigation(
                    request.user
                ),
            },
        )

    with transaction.atomic():
        application = get_object_or_404(
            LandlordApplication.objects.select_for_update().select_related(
                "user"
            ),
            pk=application_id,
        )
        application.user = User.objects.select_for_update().get(
            pk=application.user_id
        )
        _record_landlord_application_decision(
            application,
            form.cleaned_data["status"],
            request.user,
            form.cleaned_data["reason"],
        )

    messages.success(
        request,
        "Landlord application {}.".format(
            form.cleaned_data["status"].lower()
        ),
    )
    return redirect(
        "administrator_application_detail",
        application_id=application.pk,
    )


@login_required
def administrator_properties(request):
    _require_admin_model_access(
        request,
        "rooms.view_property",
        "rooms.change_property",
    )
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "")
    can_view_rooms = _has_admin_model_access(
        request.user,
        "rooms.view_room",
        "rooms.change_room",
    )
    properties = Property.objects.select_related("landlord")
    if can_view_rooms:
        properties = properties.annotate(
            room_count=Count("rooms"),
            active_room_count=Count(
                "rooms",
                filter=Q(rooms__is_active=True),
            ),
        )
    if query:
        properties = properties.filter(
            Q(property_name__icontains=query)
            | Q(location__icontains=query)
            | Q(landlord__first_name__icontains=query)
            | Q(landlord__last_name__icontains=query)
            | Q(landlord__username__icontains=query)
            | Q(landlord__email__icontains=query)
        )
    if status_filter in Property.ApprovalStatus.values:
        properties = properties.filter(approval_status=status_filter)
    properties = properties.order_by("property_name", "pk")
    page_obj = Paginator(properties, 25).get_page(
        request.GET.get("page")
    )
    rows = []
    for property_instance in page_obj.object_list:
        cells = [
            property_instance.property_name,
            property_instance.landlord.get_full_name()
            or property_instance.landlord.username,
            property_instance.location,
            property_instance.get_approval_status_display(),
        ]
        if can_view_rooms:
            cells.extend(
                (
                    property_instance.room_count,
                    property_instance.active_room_count,
                )
            )
        rows.append(
            {
                "cells": tuple(cells),
                "url": reverse(
                    "administrator_property_review",
                    kwargs={"property_id": property_instance.pk},
                ),
            }
        )
    columns = ["Property", "Landlord", "Location", "Approval"]
    if can_view_rooms:
        columns.extend(("Rooms", "Active rooms"))
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Properties",
            "Review registered properties, approval status, ownership and room counts.",
            "properties",
            columns,
            rows,
            page_obj,
            filters=(
                {
                    "name": "status",
                    "label": "Approval status",
                    "value": status_filter,
                    "options": (
                        ("", "All statuses"),
                        *Property.ApprovalStatus.choices,
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_rooms(request):
    _require_admin_model_access(
        request,
        "rooms.view_room",
        "rooms.change_room",
    )
    query = request.GET.get("q", "").strip()
    room_status = request.GET.get("status", "")
    active_filter = request.GET.get("active", "")
    can_view_allocations = _has_admin_model_access(
        request.user,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    rooms = Room.objects.select_related(
        "property",
        "property__landlord",
    )
    if can_view_allocations:
        rooms = rooms.annotate(
            occupied_count=Count(
                "allocations",
                filter=Q(
                    allocations__active_student__isnull=False,
                    allocations__released_at__isnull=True,
                ),
            ),
        )
    if query:
        rooms = rooms.filter(
            Q(room_number__icontains=query)
            | Q(property__property_name__icontains=query)
            | Q(property__location__icontains=query)
            | Q(property__landlord__first_name__icontains=query)
            | Q(property__landlord__last_name__icontains=query)
            | Q(property__landlord__username__icontains=query)
        )
    if room_status in Room.Status.values:
        rooms = rooms.filter(status=room_status)
    if active_filter == "active":
        rooms = rooms.filter(is_active=True)
    elif active_filter == "inactive":
        rooms = rooms.filter(is_active=False)
    rooms = rooms.order_by(
        "property__property_name",
        "room_number",
    )
    page_obj = Paginator(rooms, 25).get_page(
        request.GET.get("page")
    )
    rows = []
    for room in page_obj.object_list:
        cells = [
            room.room_number,
            room.property.property_name,
            room.property.landlord.get_full_name()
            or room.property.landlord.username,
        ]
        if can_view_allocations:
            cells.append("{} / {}".format(room.occupied_count, room.capacity))
        cells.extend(
            (
                room.get_status_display(),
                "Active" if room.is_active else "Inactive",
                "KES {:,.2f}".format(room.monthly_rent),
            )
        )
        rows.append(
            {
                "cells": tuple(cells),
                "url": reverse(
                    "administrator_room_detail",
                    kwargs={"room_id": room.pk},
                ),
            }
        )
    columns = ["Room", "Property", "Landlord"]
    if can_view_allocations:
        columns.append("Occupancy")
    columns.extend(("Room status", "Record status", "Monthly rent"))
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Rooms",
            "Monitor room availability, current allocations and monthly rent across properties.",
            "rooms",
            columns,
            rows,
            page_obj,
            filters=(
                {
                    "name": "status",
                    "label": "Room status",
                    "value": room_status,
                    "options": (
                        ("", "All statuses"),
                        *Room.Status.choices,
                    ),
                },
                {
                    "name": "active",
                    "label": "Record",
                    "value": active_filter,
                    "options": (
                        ("", "All records"),
                        ("active", "Active"),
                        ("inactive", "Inactive"),
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_room_detail(request, room_id):
    _require_admin_model_access(
        request,
        "rooms.view_room",
        "rooms.change_room",
    )
    room = get_object_or_404(
        Room.objects.select_related("property", "property__landlord"),
        pk=room_id,
    )
    can_view_allocations = _has_admin_model_access(
        request.user,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    allocations = ()
    if can_view_allocations:
        allocations = room.allocations.filter(
            active_student__isnull=False,
            released_at__isnull=True,
        ).select_related(
            "student",
            "active_student",
        ).order_by("-allocated_at", "-pk")

    can_view_properties = _has_admin_model_access(
        request.user,
        "rooms.view_property",
        "rooms.change_property",
    )
    return render(
        request,
        "accounts/administrator_room_detail.html",
        {
            "room": room,
            "allocations": allocations,
            "can_view_allocations": can_view_allocations,
            "section": "rooms",
            "property_url": (
                reverse(
                    "administrator_property_review",
                    kwargs={"property_id": room.property_id},
                )
                if can_view_properties
                else None
            ),
            "administrator_navigation": _administrator_navigation(
                request.user
            ),
        },
    )


@login_required
def administrator_allocations(request):
    _require_admin_model_access(
        request,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "")
    allocations = Allocation.objects.select_related(
        "student",
        "room",
        "room__property",
        "room__property__landlord",
    )
    if query:
        allocations = allocations.filter(
            Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__username__icontains=query)
            | Q(student__email__icontains=query)
            | Q(room__room_number__icontains=query)
            | Q(room__property__property_name__icontains=query)
            | Q(room__property__landlord__username__icontains=query)
        )
    if status_filter == "active":
        allocations = allocations.filter(
            active_student__isnull=False,
            released_at__isnull=True,
        )
    elif status_filter == "released":
        allocations = allocations.filter(
            Q(active_student__isnull=True)
            | Q(released_at__isnull=False)
        )
    allocations = allocations.order_by("-allocated_at", "-pk")
    page_obj = Paginator(allocations, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                allocation.student.get_full_name()
                or allocation.student.username,
                allocation.student.email,
                allocation.room.property.property_name,
                allocation.room.room_number,
                _display_date(allocation.allocated_at),
                _display_date(allocation.move_in_date),
                (
                    "Active"
                    if allocation.active_student_id
                    and allocation.released_at is None
                    else "Released"
                ),
            ),
            "url": reverse(
                "administrator_allocation_detail",
                kwargs={"allocation_id": allocation.pk},
            ),
        }
        for allocation in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Allocations",
            "View student allocations and move-in status across all properties.",
            "allocations",
            (
                "Student",
                "Email",
                "Property",
                "Room",
                "Allocated",
                "Move-in",
                "Status",
            ),
            rows,
            page_obj,
            filters=(
                {
                    "name": "status",
                    "label": "Allocation status",
                    "value": status_filter,
                    "options": (
                        ("", "All statuses"),
                        ("active", "Active"),
                        ("released", "Released"),
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_allocation_detail(request, allocation_id):
    _require_admin_model_access(
        request,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    allocation = get_object_or_404(
        Allocation.objects.select_related(
            "student",
            "active_student",
            "room",
            "room__property",
            "room__property__landlord",
        ),
        pk=allocation_id,
    )
    is_active = (
        allocation.active_student_id is not None
        and allocation.released_at is None
    )
    allocation_status = (
        "Active"
        if is_active and allocation.move_in_date
        else "Awaiting move-in"
        if is_active
        else "Released"
    )
    sections = [
        (
            "Student",
            allocation.student.get_full_name()
            or allocation.student.username,
        ),
        ("Student email", allocation.student.email or "Not provided"),
        ("Property", allocation.room.property.property_name),
        ("Room", allocation.room.room_number),
        (
            "Landlord",
            allocation.room.property.landlord.get_full_name()
            or allocation.room.property.landlord.username,
        ),
        ("Allocation status", allocation_status),
        ("Allocated", _display_date(allocation.allocated_at)),
        ("Move-in date", _display_date(allocation.move_in_date)),
        ("Move-out date", _display_date(allocation.move_out_date)),
        ("Move-in deadline", _display_date(allocation.move_in_deadline)),
        ("Released at", _display_date(allocation.released_at)),
    ]
    if allocation.release_reason:
        sections.append(("Release reason", allocation.release_reason))
    if allocation.move_in_recorded_at:
        sections.append(
            (
                "Move-in recorded",
                _display_date(allocation.move_in_recorded_at),
            )
        )
    if allocation.move_out_recorded_at:
        sections.append(
            (
                "Move-out recorded",
                _display_date(allocation.move_out_recorded_at),
            )
        )

    can_view_charges = _has_admin_model_access(
        request.user,
        "rooms.view_rentcharge",
        "rooms.change_rentcharge",
    )
    can_view_payments = _has_admin_model_access(
        request.user,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )
    rent_charges = []
    if can_view_charges:
        charge_query = allocation.rent_charges.all()
        if can_view_payments:
            charge_query = charge_query.annotate(
                total_paid=Sum("payments__amount")
            )
        rent_charges = list(charge_query)
        amount_charged = sum(
            (charge.amount_due for charge in rent_charges),
            Decimal("0.00"),
        )
        sections.extend(
            (
                ("Rent charges", str(len(rent_charges))),
                (
                    "Total rent charged",
                    "KES {:,.2f}".format(amount_charged),
                ),
            )
        )

    if can_view_payments:
        payment_summary = RentPayment.objects.filter(
            charge__allocation=allocation,
        ).aggregate(
            payment_count=Count("pk"),
            amount_received=Sum("amount"),
        )
        amount_received = (
            payment_summary["amount_received"] or Decimal("0.00")
        )
        sections.extend(
            (
                (
                    "Recorded payments",
                    str(payment_summary["payment_count"]),
                ),
                (
                    "Total payments received",
                    "KES {:,.2f}".format(amount_received),
                ),
            )
        )

    if can_view_charges and can_view_payments:
        today = timezone.localdate()
        outstanding_total = Decimal("0.00")
        overdue_total = Decimal("0.00")
        for charge in rent_charges:
            paid = charge.total_paid or Decimal("0.00")
            outstanding = max(
                charge.amount_due - paid,
                Decimal("0.00"),
            )
            outstanding_total += outstanding
            if charge.due_date < today:
                overdue_total += outstanding
        sections.extend(
            (
                (
                    "Outstanding rent",
                    "KES {:,.2f}".format(outstanding_total),
                ),
                (
                    "Overdue rent",
                    "KES {:,.2f}".format(overdue_total),
                ),
            )
        )

    return render(
        request,
        "accounts/administrator_record_detail.html",
        _administrator_detail_context(
            request,
            "Allocation",
            "Read-only details for this student allocation.",
            "allocations",
            tuple(sections),
            reverse("administrator_allocations"),
        ),
    )


@login_required
def administrator_maintenance(request):
    _require_admin_model_access(
        request,
        "rooms.view_maintenanceticket",
        "rooms.change_maintenanceticket",
    )
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "")
    tickets = MaintenanceTicket.objects.select_related(
        "allocation__student",
        "allocation__room",
        "allocation__room__property",
        "allocation__room__property__landlord",
    )
    if query:
        tickets = tickets.filter(
            Q(subject__icontains=query)
            | Q(description__icontains=query)
            | Q(allocation__student__first_name__icontains=query)
            | Q(allocation__student__last_name__icontains=query)
            | Q(allocation__student__email__icontains=query)
            | Q(allocation__room__room_number__icontains=query)
            | Q(allocation__room__property__property_name__icontains=query)
        )
    if status_filter in MaintenanceTicket.Status.values:
        tickets = tickets.filter(status=status_filter)
    tickets = tickets.order_by("-created_at", "-pk")
    page_obj = Paginator(tickets, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                ticket.subject,
                ticket.allocation.student.get_full_name()
                or ticket.allocation.student.username,
                ticket.allocation.room.property.property_name,
                ticket.allocation.room.room_number,
                ticket.get_status_display(),
                _display_date(ticket.created_at),
            ),
            "url": reverse(
                "administrator_maintenance_detail",
                kwargs={"ticket_id": ticket.pk},
            ),
        }
        for ticket in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Maintenance tickets",
            "Monitor maintenance requests and landlord responses across properties.",
            "maintenance",
            ("Subject", "Student", "Property", "Room", "Status", "Created"),
            rows,
            page_obj,
            filters=(
                {
                    "name": "status",
                    "label": "Ticket status",
                    "value": status_filter,
                    "options": (
                        ("", "All statuses"),
                        *MaintenanceTicket.Status.choices,
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_maintenance_detail(request, ticket_id):
    _require_admin_model_access(
        request,
        "rooms.view_maintenanceticket",
        "rooms.change_maintenanceticket",
    )
    ticket = get_object_or_404(
        MaintenanceTicket.objects.select_related(
            "allocation__student",
            "allocation__room",
            "allocation__room__property",
            "allocation__room__property__landlord",
        ),
        pk=ticket_id,
    )
    sections = (
        ("Student", ticket.allocation.student.get_full_name() or ticket.allocation.student.username),
        ("Student email", ticket.allocation.student.email),
        ("Property", ticket.allocation.room.property.property_name),
        ("Room", ticket.allocation.room.room_number),
        ("Landlord", ticket.allocation.room.property.landlord.get_full_name() or ticket.allocation.room.property.landlord.username),
        ("Status", ticket.get_status_display()),
        ("Created", _display_date(ticket.created_at)),
        ("Last updated", _display_date(ticket.updated_at)),
        ("Description", ticket.description),
        ("Landlord response", ticket.landlord_response or "No response recorded."),
    )
    return render(
        request,
        "accounts/administrator_record_detail.html",
        _administrator_detail_context(
            request,
            ticket.subject,
            "Read-only maintenance ticket details.",
            "maintenance",
            sections,
            reverse("administrator_maintenance"),
        ),
    )


@login_required
def administrator_feedback(request):
    _require_admin_model_access(
        request,
        "rooms.view_feedback",
        "rooms.change_feedback",
    )
    query = request.GET.get("q", "").strip()
    rating_filter = request.GET.get("rating", "")
    feedback_items = Feedback.objects.select_related(
        "student",
        "property",
        "property__landlord",
    )
    if query:
        feedback_items = feedback_items.filter(
            Q(comments__icontains=query)
            | Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__email__icontains=query)
            | Q(property__property_name__icontains=query)
            | Q(property__landlord__username__icontains=query)
        )
    if rating_filter in ("1", "2", "3", "4", "5"):
        feedback_items = feedback_items.filter(rating=int(rating_filter))
    feedback_items = feedback_items.order_by("-created_at", "-pk")
    page_obj = Paginator(feedback_items, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                feedback.student.get_full_name()
                or feedback.student.username,
                feedback.property.property_name,
                feedback.rating,
                "Responded" if feedback.landlord_response else "Awaiting response",
                _display_date(feedback.created_at),
            ),
            "url": reverse(
                "administrator_feedback_detail",
                kwargs={"feedback_id": feedback.pk},
            ),
        }
        for feedback in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Student feedback",
            "Review student feedback and landlord responses across properties.",
            "feedback",
            ("Student", "Property", "Rating", "Response", "Submitted"),
            rows,
            page_obj,
            filters=(
                {
                    "name": "rating",
                    "label": "Rating",
                    "value": rating_filter,
                    "options": (
                        ("", "All ratings"),
                        ("1", "1 star"),
                        ("2", "2 stars"),
                        ("3", "3 stars"),
                        ("4", "4 stars"),
                        ("5", "5 stars"),
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_feedback_detail(request, feedback_id):
    _require_admin_model_access(
        request,
        "rooms.view_feedback",
        "rooms.change_feedback",
    )
    feedback = get_object_or_404(
        Feedback.objects.select_related(
            "student",
            "property",
            "property__landlord",
        ),
        pk=feedback_id,
    )
    sections = (
        ("Student", feedback.student.get_full_name() or feedback.student.username),
        ("Student email", feedback.student.email),
        ("Property", feedback.property.property_name),
        ("Landlord", feedback.property.landlord.get_full_name() or feedback.property.landlord.username),
        ("Rating", "{}/5".format(feedback.rating)),
        ("Submitted", _display_date(feedback.created_at)),
        ("Comments", feedback.comments),
        ("Landlord response", feedback.landlord_response or "No response recorded."),
    )
    return render(
        request,
        "accounts/administrator_record_detail.html",
        _administrator_detail_context(
            request,
            "Feedback for {}".format(feedback.property.property_name),
            "Read-only student feedback details.",
            "feedback",
            sections,
            reverse("administrator_feedback"),
        ),
    )


@login_required
def administrator_notices(request):
    _require_admin_model_access(
        request,
        "rooms.view_notice",
        "rooms.change_notice",
    )
    query = request.GET.get("q", "").strip()
    notices = Notice.objects.select_related(
        "property",
        "property__landlord",
    )
    if query:
        notices = notices.filter(
            Q(title__icontains=query)
            | Q(message__icontains=query)
            | Q(property__property_name__icontains=query)
            | Q(property__landlord__username__icontains=query)
        )
    notices = notices.order_by("-publication_date", "-pk")
    page_obj = Paginator(notices, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                notice.title,
                notice.property.property_name,
                notice.property.landlord.get_full_name()
                or notice.property.landlord.username,
                _display_date(notice.publication_date),
            ),
            "url": reverse(
                "administrator_notice_detail",
                kwargs={"notice_id": notice.pk},
            ),
        }
        for notice in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Notices",
            "Monitor notices published across all registered properties.",
            "notices",
            ("Notice", "Property", "Landlord", "Publication date"),
            rows,
            page_obj,
        ),
    )


@login_required
def administrator_notice_detail(request, notice_id):
    _require_admin_model_access(
        request,
        "rooms.view_notice",
        "rooms.change_notice",
    )
    notice = get_object_or_404(
        Notice.objects.select_related("property", "property__landlord"),
        pk=notice_id,
    )
    sections = (
        ("Property", notice.property.property_name),
        ("Landlord", notice.property.landlord.get_full_name() or notice.property.landlord.username),
        ("Published", _display_date(notice.publication_date)),
        ("Message", notice.message),
    )
    return render(
        request,
        "accounts/administrator_record_detail.html",
        _administrator_detail_context(
            request,
            notice.title,
            "Read-only property notice details.",
            "notices",
            sections,
            reverse("administrator_notices"),
        ),
    )


@login_required
def administrator_rent_charges(request):
    _require_admin_model_access(
        request,
        "rooms.view_rentcharge",
        "rooms.change_rentcharge",
    )
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "")
    today = timezone.localdate()
    can_view_payments = _has_admin_model_access(
        request.user,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )
    charges = RentCharge.objects.select_related(
        "allocation__student",
        "allocation__room",
        "allocation__room__property",
        "allocation__room__property__landlord",
    )
    if can_view_payments:
        charges = charges.annotate(total_paid=Sum("payments__amount"))
    if query:
        charges = charges.filter(
            Q(allocation__student__first_name__icontains=query)
            | Q(allocation__student__last_name__icontains=query)
            | Q(allocation__student__username__icontains=query)
            | Q(allocation__student__email__icontains=query)
            | Q(allocation__room__room_number__icontains=query)
            | Q(allocation__room__property__property_name__icontains=query)
            | Q(allocation__room__property__landlord__username__icontains=query)
        )
    if can_view_payments:
        unpaid_filter = Q(total_paid__isnull=True) | Q(
            total_paid__lt=F("amount_due")
        )
        if status_filter == "outstanding":
            charges = charges.filter(unpaid_filter)
        elif status_filter == "overdue":
            charges = charges.filter(due_date__lt=today).filter(unpaid_filter)
        elif status_filter == "paid":
            charges = charges.filter(total_paid__gte=F("amount_due"))
    charges = charges.order_by("-billing_month", "-pk")
    page_obj = Paginator(charges, 25).get_page(
        request.GET.get("page")
    )
    rows = []
    for charge in page_obj.object_list:
        cells = [
            charge.allocation.student.get_full_name()
            or charge.allocation.student.username,
            charge.allocation.room.property.property_name,
            charge.billing_month.strftime("%B %Y"),
            "KES {:,.2f}".format(charge.amount_due),
        ]
        if can_view_payments:
            paid = charge.total_paid or Decimal("0.00")
            outstanding = max(charge.amount_due - paid, Decimal("0.00"))
            status = (
                "Overdue"
                if charge.due_date < today
                and outstanding > Decimal("0.00")
                else "Outstanding"
                if outstanding > Decimal("0.00")
                else "Paid"
            )
            cells.extend(
                (
                    "KES {:,.2f}".format(paid),
                    "KES {:,.2f}".format(outstanding),
                )
            )
        cells.append(_display_date(charge.due_date))
        if can_view_payments:
            cells.append(status)
        rows.append(
            {
                "cells": tuple(cells),
                "url": reverse(
                    "administrator_rent_charge_detail",
                    kwargs={"charge_id": charge.pk},
                ),
            }
        )
    columns = ["Student", "Property", "Billing month", "Charged"]
    if can_view_payments:
        columns.extend(("Paid", "Outstanding"))
    columns.append("Due date")
    if can_view_payments:
        columns.append("Status")
    status_options = [("", "All charges")]
    if can_view_payments:
        status_options.extend(
            (
                ("outstanding", "Outstanding"),
                ("overdue", "Overdue"),
                ("paid", "Paid"),
            )
        )
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Rent charges",
            "Read-only system-wide charges, payments received and outstanding balances.",
            "rent_charges",
            columns,
            rows,
            page_obj,
            filters=(
                {
                    "name": "status",
                    "label": "Balance status",
                    "value": status_filter,
                    "options": status_options,
                },
            ),
        ),
    )


@login_required
def administrator_rent_charge_detail(request, charge_id):
    _require_admin_model_access(
        request,
        "rooms.view_rentcharge",
        "rooms.change_rentcharge",
    )
    can_view_payments = _has_admin_model_access(
        request.user,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )
    charge_query = RentCharge.objects.select_related(
            "allocation__student",
            "allocation__room",
            "allocation__room__property",
            "allocation__room__property__landlord",
    )
    if can_view_payments:
        charge_query = charge_query.annotate(
            total_paid=Sum("payments__amount")
        )
    charge = get_object_or_404(charge_query, pk=charge_id)
    paid = None
    if can_view_payments:
        paid = charge.total_paid or Decimal("0.00")
    outstanding = (
        max(charge.amount_due - paid, Decimal("0.00"))
        if can_view_payments
        else None
    )
    payments = (
        charge.payments.select_related(
            "recorded_by",
            "student",
        ).order_by("-payment_date", "-recorded_at")
        if can_view_payments
        else ()
    )
    payment_rows = [
        {
            "date": _display_date(payment.payment_date),
            "amount": "KES {:,.2f}".format(payment.amount),
            "method": payment.get_method_display(),
            "reference": payment.reference_number or "Not provided",
            "recorded_by": (
                payment.recorded_by.get_full_name()
                or payment.recorded_by.username
            ),
        }
        for payment in payments
    ]
    sections = [
        ("Student", charge.allocation.student.get_full_name() or charge.allocation.student.username),
        ("Student email", charge.allocation.student.email),
        ("Property", charge.allocation.room.property.property_name),
        ("Room", charge.allocation.room.room_number),
        ("Landlord", charge.allocation.room.property.landlord.get_full_name() or charge.allocation.room.property.landlord.username),
        ("Billing month", charge.billing_month.strftime("%B %Y")),
        ("Due date", _display_date(charge.due_date)),
        ("Amount charged", "KES {:,.2f}".format(charge.amount_due)),
    ]
    if can_view_payments:
        sections.extend(
            (
                ("Paid", "KES {:,.2f}".format(paid)),
                ("Outstanding", "KES {:,.2f}".format(outstanding)),
            )
        )
    return render(
        request,
        "accounts/administrator_financial_detail.html",
        _administrator_detail_context(
            request,
            "Rent charge",
            "Read-only charge and payment history.",
            "rent_charges",
            tuple(sections),
            reverse("administrator_rent_charges"),
            payment_rows=payment_rows,
            can_view_payments=can_view_payments,
        ),
    )


@login_required
def administrator_rent_payments(request):
    _require_admin_model_access(
        request,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )
    query = request.GET.get("q", "").strip()
    method_filter = request.GET.get("method", "")
    payments = RentPayment.objects.select_related(
        "student",
        "charge",
        "allocation__room",
        "allocation__room__property",
        "recorded_by",
    )
    if query:
        payments = payments.filter(
            Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__username__icontains=query)
            | Q(student__email__icontains=query)
            | Q(reference_number__icontains=query)
            | Q(allocation__room__room_number__icontains=query)
            | Q(allocation__room__property__property_name__icontains=query)
        )
    if method_filter in RentPayment.Method.values:
        payments = payments.filter(method=method_filter)
    payments = payments.order_by("-payment_date", "-recorded_at", "-pk")
    page_obj = Paginator(payments, 25).get_page(
        request.GET.get("page")
    )
    rows = [
        {
            "cells": (
                payment.student.get_full_name() or payment.student.username,
                payment.allocation.room.property.property_name,
                payment.charge.billing_month.strftime("%B %Y"),
                "KES {:,.2f}".format(payment.amount),
                payment.get_method_display(),
                _display_date(payment.payment_date),
                payment.reference_number or "Not provided",
            ),
            "url": reverse(
                "administrator_rent_payment_detail",
                kwargs={"payment_id": payment.pk},
            ),
        }
        for payment in page_obj.object_list
    ]
    return render(
        request,
        "accounts/administrator_list.html",
        _administrator_list_context(
            request,
            "Rent payments",
            "Read-only history of payments recorded by landlords.",
            "rent_payments",
            (
                "Student",
                "Property",
                "Billing month",
                "Amount",
                "Method",
                "Payment date",
                "Reference",
            ),
            rows,
            page_obj,
            filters=(
                {
                    "name": "method",
                    "label": "Payment method",
                    "value": method_filter,
                    "options": (
                        ("", "All methods"),
                        *RentPayment.Method.choices,
                    ),
                },
            ),
        ),
    )


@login_required
def administrator_rent_payment_detail(request, payment_id):
    _require_admin_model_access(
        request,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )
    payment = get_object_or_404(
        RentPayment.objects.select_related(
            "student",
            "charge",
            "allocation__room",
            "allocation__room__property",
            "allocation__room__property__landlord",
            "recorded_by",
        ),
        pk=payment_id,
    )
    sections = (
        ("Student", payment.student.get_full_name() or payment.student.username),
        ("Student email", payment.student.email),
        ("Property", payment.allocation.room.property.property_name),
        ("Room", payment.allocation.room.room_number),
        ("Landlord", payment.allocation.room.property.landlord.get_full_name() or payment.allocation.room.property.landlord.username),
        ("Billing month", payment.charge.billing_month.strftime("%B %Y")),
        ("Amount", "KES {:,.2f}".format(payment.amount)),
        ("Payment method", payment.get_method_display()),
        ("Payment date", _display_date(payment.payment_date)),
        ("Reference", payment.reference_number or "Not provided"),
        ("Recorded by", payment.recorded_by.get_full_name() or payment.recorded_by.username),
        ("Recorded at", _display_date(payment.recorded_at)),
    )
    return render(
        request,
        "accounts/administrator_record_detail.html",
        _administrator_detail_context(
            request,
            "Rent payment",
            "Read-only payment record.",
            "rent_payments",
            sections,
            reverse("administrator_rent_payments"),
        ),
    )


@login_required
def administrator_reports(request):
    if not _can_view_administrator_reports(request.user):
        raise PermissionDenied(
            "You do not have permission to access administrator reports."
        )

    can_view_users = _has_admin_model_access(
        request.user,
        "accounts.view_user",
        "accounts.change_user",
    )
    can_view_student_profiles = _has_admin_model_access(
        request.user,
        "accounts.view_studentprofile",
        "accounts.change_studentprofile",
    )
    can_view_properties = _has_admin_model_access(
        request.user,
        "rooms.view_property",
        "rooms.change_property",
    )
    can_view_rooms = _has_admin_model_access(
        request.user,
        "rooms.view_room",
        "rooms.change_room",
    )
    can_view_allocations = _has_admin_model_access(
        request.user,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    can_view_maintenance = _has_admin_model_access(
        request.user,
        "rooms.view_maintenanceticket",
        "rooms.change_maintenanceticket",
    )
    can_view_charges = _has_admin_model_access(
        request.user,
        "rooms.view_rentcharge",
        "rooms.change_rentcharge",
    )
    can_view_payments = _has_admin_model_access(
        request.user,
        "rooms.view_rentpayment",
        "rooms.change_rentpayment",
    )

    account_summary = None
    if can_view_users or can_view_student_profiles:
        account_summary = {
            "students": User.objects.filter(
                role=User.Role.STUDENT
            ).count(),
            "landlords": User.objects.filter(
                role=User.Role.LANDLORD
            ).count(),
            "approved_landlords": User.objects.filter(
                role=User.Role.LANDLORD,
                approval_status=ApprovalStatus.APPROVED,
            ).count(),
            "pending_landlords": User.objects.filter(
                role=User.Role.LANDLORD,
                approval_status=ApprovalStatus.PENDING,
            ).count(),
        }

    accommodation_summary = None
    if can_view_properties or can_view_rooms or can_view_allocations:
        accommodation_summary = {}
        if can_view_properties:
            accommodation_summary.update(
                {
                    "properties": Property.objects.count(),
                    "approved_properties": Property.objects.filter(
                        approval_status=Property.ApprovalStatus.APPROVED
                    ).count(),
                    "pending_properties": Property.objects.filter(
                        approval_status=Property.ApprovalStatus.PENDING
                    ).count(),
                }
            )
        if can_view_rooms:
            accommodation_summary.update(
                {
                    "rooms": Room.objects.count(),
                    "active_rooms": Room.objects.filter(
                        is_active=True
                    ).count(),
                    "capacity": (
                        Room.objects.filter(is_active=True).aggregate(
                            capacity=Sum("capacity")
                        )["capacity"]
                        or 0
                    ),
                }
            )
        if can_view_allocations:
            accommodation_summary["active_allocations"] = (
                Allocation.objects.filter(
                    active_student__isnull=False,
                    released_at__isnull=True,
                    room__is_active=True,
                ).count()
            )
            if can_view_rooms:
                capacity = accommodation_summary.get("capacity", 0)
                occupied = accommodation_summary["active_allocations"]
                accommodation_summary["occupancy_percent"] = (
                    round(occupied * 100 / capacity, 1)
                    if capacity
                    else 0
                )

    maintenance_summary = None
    if can_view_maintenance:
        status_counts = dict(
            MaintenanceTicket.objects.values("status")
            .annotate(total=Count("pk"))
            .values_list("status", "total")
        )
        maintenance_summary = {
            "total": sum(status_counts.values()),
            "statuses": tuple(
                (
                    label,
                    status_counts.get(value, 0),
                )
                for value, label in MaintenanceTicket.Status.choices
            ),
        }

    financial_summary = None
    if can_view_charges or can_view_payments:
        financial_summary = {}
        if can_view_charges:
            financial_summary["charge_count"] = RentCharge.objects.count()
            financial_summary["amount_charged"] = (
                RentCharge.objects.aggregate(total=Sum("amount_due"))[
                    "total"
                ]
                or Decimal("0.00")
            )
        if can_view_payments:
            financial_summary["payment_count"] = RentPayment.objects.count()
            financial_summary["amount_received"] = (
                RentPayment.objects.aggregate(total=Sum("amount"))["total"]
                or Decimal("0.00")
            )
        if can_view_charges and can_view_payments:
            today = timezone.localdate()
            totals = {
                "amount_due": Decimal("0.00"),
                "amount_paid": Decimal("0.00"),
                "outstanding": Decimal("0.00"),
                "overdue": Decimal("0.00"),
            }
            charge_amounts = RentCharge.objects.annotate(
                total_paid=Sum("payments__amount")
            ).values_list("amount_due", "due_date", "total_paid")
            for amount_due, due_date, total_paid in charge_amounts:
                paid = total_paid or Decimal("0.00")
                outstanding = max(amount_due - paid, Decimal("0.00"))
                totals["amount_due"] += amount_due
                totals["amount_paid"] += paid
                totals["outstanding"] += outstanding
                if due_date < today:
                    totals["overdue"] += outstanding
            financial_summary.update(totals)

    return render(
        request,
        "accounts/administrator_reports.html",
        {
            "account_summary": account_summary,
            "accommodation_summary": accommodation_summary,
            "maintenance_summary": maintenance_summary,
            "financial_summary": financial_summary,
            "can_view_users": can_view_users,
            "can_view_student_profiles": can_view_student_profiles,
            "can_view_properties": can_view_properties,
            "can_view_rooms": can_view_rooms,
            "can_view_allocations": can_view_allocations,
            "can_view_maintenance": can_view_maintenance,
            "can_view_charges": can_view_charges,
            "can_view_payments": can_view_payments,
            "administrator_navigation": _administrator_navigation(
                request.user
            ),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def administrator_property_review(request, property_id):
    can_review = _is_authorized_smartrent_admin(
        request.user,
        "rooms.change_property",
    )
    can_view = _is_authorized_smartrent_admin(
        request.user,
        "rooms.view_property",
    )
    if not (can_review or can_view):
        raise PermissionDenied(
            "Only authorized SmartRent administrators can view properties."
        )
    if request.method == "POST" and not can_review:
        raise PermissionDenied(
            "Property approval requires change permission."
        )

    property_instance = get_object_or_404(
        Property.objects.select_related("landlord"),
        pk=property_id,
    )
    if request.method == "POST":
        form = PropertyApprovalForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                property_instance = Property.objects.select_for_update().get(
                    pk=property_id,
                )
                status = form.cleaned_data["status"]
                rejection_reason = (
                    form.cleaned_data["rejection_reason"].strip()
                    if status == Property.ApprovalStatus.REJECTED
                    else ""
                )
                property_instance.approval_status = status
                property_instance.save(update_fields=("approval_status",))
                PropertyApprovalDecision.objects.create(
                    property=property_instance,
                    status=status,
                    decided_by=request.user,
                    rejection_reason=rejection_reason,
                )
            messages.success(
                request,
                "Property {}.".format(status.lower()),
            )
            return redirect(
                "administrator_property_review",
                property_id=property_instance.pk,
            )
    else:
        form = PropertyApprovalForm()

    can_view_rooms = _has_admin_model_access(
        request.user,
        "rooms.view_room",
        "rooms.change_room",
    )
    can_view_allocations = _has_admin_model_access(
        request.user,
        "rooms.view_allocation",
        "rooms.change_allocation",
    )
    property_rooms = property_instance.rooms.none()
    if can_view_rooms:
        property_rooms = property_instance.rooms.all()
        if can_view_allocations:
            property_rooms = property_rooms.annotate(
                occupied_count=Count(
                    "allocations",
                    filter=Q(
                        allocations__active_student__isnull=False,
                        allocations__released_at__isnull=True,
                    ),
                ),
            )

    return render(
        request,
        "accounts/administrator_property_review.html",
        {
            "property": property_instance,
            "form": form if can_review else None,
            "can_review": can_review,
            "rooms": property_rooms,
            "can_view_rooms": can_view_rooms,
            "can_view_allocations": can_view_allocations,
            "approval_decisions": property_instance.approval_decisions.select_related(
                "decided_by"
            ),
            "can_view_application": _is_authorized_smartrent_admin(
                request.user,
                "accounts.view_landlordapplication",
            )
            or _is_authorized_smartrent_admin(
                request.user,
                "accounts.change_landlordapplication",
            ),
        },
    )


@login_required
@require_http_methods(["GET"])
def administrator_application_document(request, application_id):
    if not (
        _is_authorized_smartrent_admin(
            request.user,
            "accounts.view_landlordapplication",
        )
        or _is_authorized_smartrent_admin(
            request.user,
            "accounts.change_landlordapplication",
        )
    ):
        raise PermissionDenied(
            "Only authorized SmartRent administrators can view application documents."
        )

    application = get_object_or_404(
        LandlordApplication.objects.select_related("user"),
        pk=application_id,
    )
    if not application.identity_document:
        raise Http404("No identity document is available.")
    return _private_document_response(application.identity_document)


@login_required
@require_http_methods(["GET"])
def administrator_property_document(request, property_id, document_type):
    if not (
        _is_authorized_smartrent_admin(
            request.user,
            "rooms.view_property",
        )
        or _is_authorized_smartrent_admin(
            request.user,
            "rooms.change_property",
        )
    ):
        raise PermissionDenied(
            "Only authorized SmartRent administrators can view property documents."
        )

    property_instance = get_object_or_404(Property, pk=property_id)
    document_fields = {
        "ownership": property_instance.ownership_document,
        "management": property_instance.management_authorization_document,
    }
    document = document_fields.get(document_type)
    if document is None:
        raise Http404("Unknown verification document.")
    if not document:
        raise Http404("No verification document is available.")
    return _private_document_response(document)


def _private_document_response(document):
    response = FileResponse(
        document.open("rb"),
        as_attachment=True,
        filename=document.name.rsplit("/", 1)[-1],
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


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
        form = LandlordRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                user = form.save()
                LandlordApplication.objects.create(
                    user=user,
                    contact_phone=form.cleaned_data["contact_phone"],
                    applicant_type=form.cleaned_data["applicant_type"],
                    identity_document_type=form.cleaned_data[
                        "identity_document_type"
                    ],
                    identity_number_hash=hash_identity_number(
                        form.cleaned_data["identity_document_number"]
                    ),
                    identity_number_last_four=form.cleaned_data[
                        "identity_document_number"
                    ][-4:],
                    identity_document=form.cleaned_data[
                        "identity_document"
                    ],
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
def landlord_student_overview(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view allocated students."
        )

    allocations = (
        Allocation.objects.filter(
            active_student__isnull=False,
            room__property__landlord=request.user,
        )
        .select_related(
            "active_student",
            "active_student__student_profile",
            "room",
            "room__property",
        )
        .order_by(
            "active_student__last_name",
            "active_student__first_name",
            "active_student__username",
        )
    )
    return render(
        request,
        "accounts/landlord_student_overview.html",
        {
            "allocations": allocations,
            "student_count": allocations.count(),
            "today": timezone.localdate(),
        },
    )


@login_required
def landlord_student_detail(request, student_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view student details."
        )

    allocation = get_object_or_404(
        Allocation.objects.select_related(
            "active_student",
            "active_student__student_profile",
            "room",
            "room__property",
        ).filter(
            active_student__isnull=False,
            active_student_id=student_id,
            room__property__landlord=request.user,
        ),
    )
    return render(
        request,
        "accounts/landlord_student_detail.html",
        {
            "allocation": allocation,
            "student": allocation.active_student,
            "today": timezone.localdate(),
        },
    )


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
    if not _is_smartrent_administrator(request.user):
        raise PermissionDenied("Administrator access is required.")

    today = timezone.localdate()

    can_review_applications = _is_authorized_smartrent_admin(
        request.user,
        "accounts.change_landlordapplication",
    )
    can_manage_property_approvals = _is_authorized_smartrent_admin(
        request.user,
        "rooms.change_property",
    )

    landlords = (
        User.objects.filter(role=User.Role.LANDLORD)
        .prefetch_related(
            Prefetch(
                "properties",
                queryset=Property.objects.order_by("property_name"),
                to_attr="admin_properties",
            ),
            "landlord_application",
        )
        .order_by("last_name", "first_name", "username")
    )

    if not (can_review_applications or can_manage_property_approvals):
        landlords = User.objects.none()

    # System-wide account and accommodation statistics.
    student_count = User.objects.filter(
        role=User.Role.STUDENT
    ).count()

    landlord_count = User.objects.filter(
        role=User.Role.LANDLORD
    ).count()

    property_count = Property.objects.count()
    pending_property_count = Property.objects.filter(
        approval_status=Property.ApprovalStatus.PENDING
    ).count()

    room_count = Room.objects.count()
    available_room_count = Room.objects.filter(
        is_active=True,
        status=Room.Status.AVAILABLE,
    ).count()

    active_allocation_count = Allocation.objects.filter(
        active_student__isnull=False
    ).count()

    open_maintenance_count = MaintenanceTicket.objects.exclude(
        status=MaintenanceTicket.Status.RESOLVED
    ).count()

    # Calculate rent totals while accounting for partial payments.
    rent_charges = RentCharge.objects.annotate(
        total_paid=Sum("payments__amount")
    ).values_list(
        "amount_due",
        "due_date",
        "total_paid",
    )

    rent_charged_total = Decimal("0.00")
    payments_received_total = Decimal("0.00")
    outstanding_rent_total = Decimal("0.00")
    overdue_rent_total = Decimal("0.00")

    for amount_due, due_date, total_paid in rent_charges:
        paid = total_paid or Decimal("0.00")
        outstanding = max(amount_due - paid, Decimal("0.00"))

        rent_charged_total += amount_due
        payments_received_total += paid
        outstanding_rent_total += outstanding

        if due_date < today and outstanding > Decimal("0.00"):
            overdue_rent_total += outstanding

    return render(
        request,
        "accounts/administrator_dashboard.html",
        {
            "pending_application_count": LandlordApplication.objects.filter(
                user__approval_status=ApprovalStatus.PENDING
            ).count(),
            "landlords": landlords,
            "can_review_applications": can_review_applications,
            "can_view_applications": _has_admin_model_access(
                request.user,
                "accounts.view_landlordapplication",
                "accounts.change_landlordapplication",
            ),
            "can_manage_property_approvals": (
                can_manage_property_approvals
            ),
            "can_view_properties": _has_admin_model_access(
                request.user,
                "rooms.view_property",
                "rooms.change_property",
            ),
            "can_view_rooms": _has_admin_model_access(
                request.user,
                "rooms.view_room",
                "rooms.change_room",
            ),
            "can_view_allocations": _has_admin_model_access(
                request.user,
                "rooms.view_allocation",
                "rooms.change_allocation",
            ),
            "can_view_maintenance": _has_admin_model_access(
                request.user,
                "rooms.view_maintenanceticket",
                "rooms.change_maintenanceticket",
            ),
            "can_view_feedback": _has_admin_model_access(
                request.user,
                "rooms.view_feedback",
                "rooms.change_feedback",
            ),
            "can_view_notices": _has_admin_model_access(
                request.user,
                "rooms.view_notice",
                "rooms.change_notice",
            ),
            "can_view_rent_charges": _has_admin_model_access(
                request.user,
                "rooms.view_rentcharge",
                "rooms.change_rentcharge",
            ),
            "can_view_rent_payments": _has_admin_model_access(
                request.user,
                "rooms.view_rentpayment",
                "rooms.change_rentpayment",
            ),
            "can_view_reports": _can_view_administrator_reports(
                request.user
            ),
            "can_manage_student_records": (
                request.user.is_staff
                and request.user.role == User.Role.ADMINISTRATOR
                and (
                    request.user.has_perm("accounts.view_studentprofile")
                    or request.user.has_perm("accounts.change_studentprofile")
                )
            ),
            "can_manage_user_records": _has_admin_model_access(
                request.user,
                "accounts.view_user",
                "accounts.change_user",
            ),
            "student_count": student_count,
            "landlord_count": landlord_count,
            "property_count": property_count,
            "pending_property_count": pending_property_count,
            "room_count": room_count,
            "available_room_count": available_room_count,
            "active_allocation_count": active_allocation_count,
            "open_maintenance_count": open_maintenance_count,
            "rent_charged_total": rent_charged_total,
            "payments_received_total": payments_received_total,
            "outstanding_rent_total": outstanding_rent_total,
            "overdue_rent_total": overdue_rent_total,
        },
    )


class PostOnlyLogoutView(LogoutView):
    http_method_names = ["post", "options"]
