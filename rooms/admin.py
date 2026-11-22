
from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from accounts.models import User

from .models import (
    Property,
    PropertyApprovalDecision,
    PropertyImage,
    PropertyInspection,
    Room,
)


class PropertyImageInline(admin.TabularInline):
    model = PropertyImage
    fields = ("image_preview", "image", "created_at")
    readonly_fields = ("image_preview", "created_at")
    extra = 0

    @admin.display(description="Uploaded photograph")
    def image_preview(self, obj):
        if not obj or not obj.image:
            return "-"

        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">'
            '<img src="{}" alt="Property photograph" '
            'style="max-height: 120px; max-width: 180px;">'
            "</a>",
            obj.image.url,
            obj.image.url,
        )


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    inlines = (PropertyImageInline,)
    exclude = (
        "ownership_document",
        "management_authorization_document",
    )
    readonly_fields = (
        "approval_status",
        "created_at",
        "ownership_document_link",
        "management_authorization_document_link",
    )

    list_display = (
        "property_name",
        "landlord",
        "location",
        "approval_status",
        "created_at",
    )

    list_filter = ("approval_status", "created_at")

    search_fields = (
        "property_name",
        "landlord__username",
        "location",
    )

    def is_smartrent_admin(self, request):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
        )

    def has_module_permission(self, request):
        return (
            self.is_smartrent_admin(request)
            and super().has_module_permission(request)
        )

    def has_view_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_view_permission(request, obj)
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_change_permission(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_delete_permission(request, obj)
        )

    @admin.display(description="Ownership evidence")
    def ownership_document_link(self, obj):
        if not obj or not obj.ownership_document:
            return "Not provided"
        url = reverse(
            "administrator_property_document",
            args=(obj.pk, "ownership"),
        )
        return format_html(
            '<a href="{}">Download ownership evidence</a>',
            url,
        )

    @admin.display(description="Management authorization")
    def management_authorization_document_link(self, obj):
        if not obj or not obj.management_authorization_document:
            return "Not provided"
        url = reverse(
            "administrator_property_document",
            args=(obj.pk, "management"),
        )
        return format_html(
            '<a href="{}">Download management authorization</a>',
            url,
        )


class PropertyInspectionForm(forms.ModelForm):
    class Meta:
        model = PropertyInspection
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()

        decision = cleaned_data.get("decision")
        checklist_fields = (
            "building_condition",
            "water_supply",
            "electricity",
            "sanitation",
            "security",
            "fire_safety",
        )

        if decision == PropertyInspection.Decision.APPROVED:
            incomplete = [
                field for field in checklist_fields
                if cleaned_data.get(field) is not True
            ]

            if incomplete:
                raise ValidationError(
                    "A property can only be approved when all six "
                    "inspection checklist items have passed."
                )

        if decision == PropertyInspection.Decision.REJECTED:
            if not cleaned_data.get("rejection_reason", "").strip():
                self.add_error(
                    "rejection_reason",
                    "A reason is required when rejecting a property.",
                )

        return cleaned_data


@admin.register(PropertyInspection)
class PropertyInspectionAdmin(admin.ModelAdmin):
    form = PropertyInspectionForm

    list_display = (
        "property",
        "inspection_date",
        "inspector",
        "decision",
        "decided_by",
        "decided_at",
    )

    list_filter = (
        "decision",
        "inspection_date",
    )

    search_fields = (
        "property__property_name",
        "property__location",
        "inspector__username",
    )

    readonly_fields = (
        "inspector",
        "decided_by",
        "decided_at",
        "created_at",
    )

    fieldsets = (
        ("Property Inspection", {
            "fields": (
                "property",
                "inspection_date",
                "inspector",
            )
        }),
        ("Inspection Checklist", {
            "fields": (
                "building_condition",
                "water_supply",
                "electricity",
                "sanitation",
                "security",
                "fire_safety",
                "inspection_notes",
            )
        }),
        ("Inspection Decision", {
            "fields": (
                "decision",
                "rejection_reason",
                "decided_by",
                "decided_at",
            )
        }),
        ("Record Information", {
            "fields": ("created_at",)
        }),
    )

    def is_smartrent_admin(self, request):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
        )

    def has_view_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_view_permission(request, obj)
        )

    def has_module_permission(self, request):
        return (
            self.is_smartrent_admin(request)
            and super().has_module_permission(request)
        )

    def has_add_permission(self, request):
        return (
            self.is_smartrent_admin(request)
            and super().has_add_permission(request)
        )

    def has_change_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_change_permission(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.decision != PropertyInspection.Decision.PENDING:
            return tuple(
                field.name for field in self.model._meta.fields
            )

        return super().get_readonly_fields(request, obj)

    def save_model(self, request, obj, form, change):
        if not self.is_smartrent_admin(request):
            raise PermissionDenied(
                "Only SmartRent administrators can manage inspections."
            )

        if change:
            previous = self.get_object(request, obj.pk)

            if (
                previous
                and previous.decision
                != PropertyInspection.Decision.PENDING
            ):
                raise PermissionDenied(
                    "Submitted inspections cannot be edited. "
                    "Create a new inspection instead."
                )
        else:
            obj.inspector = request.user

        if obj.decision in (
            PropertyInspection.Decision.APPROVED,
            PropertyInspection.Decision.REJECTED,
        ):
            obj.decided_by = request.user
            obj.decided_at = timezone.now()

        with transaction.atomic():
            super().save_model(request, obj, form, change)

            if obj.decision == PropertyInspection.Decision.APPROVED:
                Property.objects.filter(pk=obj.property_id).update(
                    approval_status=Property.ApprovalStatus.APPROVED
                )
                PropertyApprovalDecision.objects.create(
                    property_id=obj.property_id,
                    status=Property.ApprovalStatus.APPROVED,
                    decided_by=request.user,
                )

            elif obj.decision == PropertyInspection.Decision.REJECTED:
                Property.objects.filter(pk=obj.property_id).update(
                    approval_status=Property.ApprovalStatus.REJECTED
                )
                PropertyApprovalDecision.objects.create(
                    property_id=obj.property_id,
                    status=Property.ApprovalStatus.REJECTED,
                    decided_by=request.user,
                    rejection_reason=obj.rejection_reason,
                )


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = (
        "room_number",
        "property",
        "category",
        "capacity",
        "monthly_rent",
        "status",
        "is_active",
        "created_at",
    )

    list_filter = ("category", "status", "is_active", "created_at")

    search_fields = (
        "room_number",
        "property__property_name",
        "property__landlord__username",
        "property__location",
    )

    def is_smartrent_admin(self, request):
        return (
            request.user.is_authenticated
            and request.user.is_staff
            and request.user.role == User.Role.ADMINISTRATOR
        )

    def has_module_permission(self, request):
        return (
            self.is_smartrent_admin(request)
            and super().has_module_permission(request)
        )

    def has_view_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_view_permission(request, obj)
        )

    def has_add_permission(self, request):
        return (
            self.is_smartrent_admin(request)
            and super().has_add_permission(request)
        )

    def has_change_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_change_permission(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return (
            self.is_smartrent_admin(request)
            and super().has_delete_permission(request, obj)
        )
