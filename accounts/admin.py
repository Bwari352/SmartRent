from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html

from .views import (
    SmartRentAdminAuthenticationForm,
    _record_landlord_application_decision,
)
from .models import ApprovalStatus, LandlordApplication, StudentProfile, User


admin.site.login_form = SmartRentAdminAuthenticationForm


def _is_smartrent_administrator(user):
    return (
        user.is_authenticated
        and user.is_staff
        and user.role == User.Role.ADMINISTRATOR
    )


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        (None, {"fields": ("role", "approval_status")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        (None, {"fields": ("email", "role")}),
    )
    list_display = UserAdmin.list_display + ("role", "approval_status")
    list_filter = UserAdmin.list_filter + ("role", "approval_status")

    def has_module_permission(self, request):
        return (
            _is_smartrent_administrator(request.user)
            and super().has_module_permission(request)
        )

    def has_view_permission(self, request, obj=None):
        return (
            _is_smartrent_administrator(request.user)
            and super().has_view_permission(request, obj)
        )

    def has_add_permission(self, request):
        return (
            _is_smartrent_administrator(request.user)
            and super().has_add_permission(request)
        )

    def has_change_permission(self, request, obj=None):
        return (
            _is_smartrent_administrator(request.user)
            and super().has_change_permission(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return (
            _is_smartrent_administrator(request.user)
            and super().has_delete_permission(request, obj)
        )

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            super().save_model(request, obj, form, change)
            if obj.role == User.Role.STUDENT:
                StudentProfile.objects.get_or_create(user=obj)


@admin.register(LandlordApplication)
class LandlordApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "applicant_legal_name",
        "contact_phone",
        "applicant_type",
        "identity_document_type",
        "application_date",
        "approval_status",
    )
    list_filter = ("user__approval_status",)
    readonly_fields = (
        "application_date",
        "applicant_email",
        "applicant_legal_name",
        "identity_document_link",
        "identity_number_last_four",
    )
    fields = (
        "user",
        "contact_phone",
        "applicant_type",
        "applicant_legal_name",
        "applicant_email",
        "identity_document_type",
        "identity_number_last_four",
        "identity_document_link",
        "application_date",
    )
    actions = ("approve_applications", "reject_applications")

    def has_module_permission(self, request):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
            and super().has_module_permission(request)
        )

    def has_view_permission(self, request, obj=None):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
            and (
                super().has_view_permission(request, obj)
                or super().has_change_permission(request, obj)
            )
        )

    @admin.display(description="Approval status", ordering="user__approval_status")
    def approval_status(self, obj):
        return obj.user.get_approval_status_display()

    @admin.display(description="Applicant email")
    def applicant_email(self, obj):
        return obj.user.email

    @admin.display(description="Legal name", ordering="user__last_name")
    def applicant_legal_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    @admin.display(description="Identity document")
    def identity_document_link(self, obj):
        if not obj.identity_document:
            return "Not provided"
        url = reverse(
            "administrator_application_document",
            args=(obj.pk,),
        )
        return format_html(
            '<a href="{}">Download identity document</a>',
            url,
        )

    def has_change_permission(self, request, obj=None):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
            and super().has_change_permission(request, obj)
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_approve_permission(self, request):
        return (
            request.user.is_authenticated
            and request.user.role == User.Role.ADMINISTRATOR
            and self.has_change_permission(request)
        )

    def _set_approval_status(self, request, queryset, status):
        if (
            not request.user.is_authenticated
            or request.user.role != User.Role.ADMINISTRATOR
            or not self.has_change_permission(request)
        ):
            raise PermissionDenied(
                "Only SmartRent administrators with application change permission "
                "can approve or reject landlord applications."
            )

        applications = queryset.select_related("user")
        count = applications.count()
        with transaction.atomic():
            for application in applications:
                _record_landlord_application_decision(
                    application,
                    status,
                    request.user,
                )
        self.message_user(
            request,
            f"{count} landlord application(s) {status.lower()}.",
            messages.SUCCESS,
        )

    @admin.action(
        description="Approve selected applications",
        permissions=("approve",),
    )
    def approve_applications(self, request, queryset):
        self._set_approval_status(request, queryset, ApprovalStatus.APPROVED)

    @admin.action(
        description="Reject selected applications",
        permissions=("approve",),
    )
    def reject_applications(self, request, queryset):
        self._set_approval_status(request, queryset, ApprovalStatus.REJECTED)


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = (
        "full_name",
        "email",
        "student_number",
        "programme",
        "year_of_study",
    )
    list_filter = ("year_of_study", "programme")
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "user__email",
        "student_number",
    )
    readonly_fields = ("user_admin_link",)

    @admin.display(description="Full name", ordering="user__last_name")
    def full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    @admin.display(description="Email", ordering="user__email")
    def email(self, obj):
        return obj.user.email

    @admin.display(description="User account")
    def user_admin_link(self, obj):
        if not obj:
            return "-"
        url = reverse("admin:accounts_user_change", args=(obj.user_id,))
        return format_html('<a href="{}">Edit account details</a>', url)

    def get_fields(self, request, obj=None):
        fields = [
            "user",
            "student_number",
            "contact_phone",
            "programme",
            "year_of_study",
        ]
        if obj and request.user.has_perm("accounts.change_user"):
            fields.insert(1, "user_admin_link")
        return fields

    def _is_smartrent_administrator(self, request):
        return _is_smartrent_administrator(request.user)

    def has_module_permission(self, request):
        return (
            self._is_smartrent_administrator(request)
            and super().has_module_permission(request)
        )

    def has_view_permission(self, request, obj=None):
        return (
            self._is_smartrent_administrator(request)
            and super().has_view_permission(request, obj)
        )

    def has_add_permission(self, request):
        return (
            self._is_smartrent_administrator(request)
            and super().has_add_permission(request)
        )

    def has_change_permission(self, request, obj=None):
        return (
            self._is_smartrent_administrator(request)
            and super().has_change_permission(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return (
            self._is_smartrent_administrator(request)
            and super().has_delete_permission(request, obj)
        )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .filter(user__role=User.Role.STUDENT)
            .select_related("user")
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "user":
            kwargs["queryset"] = User.objects.filter(role=User.Role.STUDENT)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
