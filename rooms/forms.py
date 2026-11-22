from decimal import Decimal

from django import forms
from django.utils import timezone

from .models import (
    Allocation,
    Feedback,
    MaintenanceTicket,
    Notice,
    Property,
    PropertyImage,
    RentPayment,
    Room,
)


class MaintenanceTicketForm(forms.ModelForm):
    class Meta:
        model = MaintenanceTicket
        fields = ("subject", "description")
        labels = {
            "subject": "Issue subject",
            "description": "Describe the maintenance issue",
        }
        widgets = {
            "subject": forms.TextInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "placeholder": "For example, leaking bathroom tap",
                    "autocomplete": "off",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "maintenance-ticket-input",
                    "rows": 7,
                    "placeholder": (
                        "Describe what is happening, where it is, and when "
                        "you first noticed it."
                    ),
                }
            ),
        }


class MaintenanceTicketManagementForm(forms.ModelForm):
    class Meta:
        model = MaintenanceTicket
        fields = ("status", "landlord_response")
        labels = {
            "status": "Ticket status",
            "landlord_response": "Response to the student",
        }
        widgets = {
            "status": forms.Select(
                attrs={"class": "maintenance-ticket-input"}
            ),
            "landlord_response": forms.Textarea(
                attrs={
                    "class": "maintenance-ticket-input",
                    "rows": 5,
                    "placeholder": (
                        "Share an update or explain the work completed."
                    ),
                }
            ),
        }


class NoticeForm(forms.ModelForm):
    class Meta:
        model = Notice
        fields = ("property", "title", "message", "publication_date")
        labels = {
            "property": "Property",
            "title": "Notice title",
            "message": "Notice message",
            "publication_date": "Publication date",
        }
        widgets = {
            "property": forms.Select(
                attrs={"class": "maintenance-ticket-input"}
            ),
            "title": forms.TextInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "placeholder": "Enter a clear notice title",
                }
            ),
            "message": forms.Textarea(
                attrs={
                    "class": "maintenance-ticket-input",
                    "rows": 7,
                    "placeholder": "Write the information students need.",
                }
            ),
            "publication_date": forms.DateInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "type": "date",
                }
            ),
        }

    def __init__(self, *args, landlord, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["property"].queryset = Property.objects.filter(
            landlord=landlord,
        )
        self.fields["property"].empty_label = "Select one of your properties"


class FeedbackForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        choices=tuple((value, "{} star{}".format(
            value,
            "" if value == 1 else "s",
        )) for value in range(1, 6)),
        coerce=int,
        label="Rating",
        widget=forms.Select(
            attrs={"class": "maintenance-ticket-input"}
        ),
    )
    comments = forms.CharField(
        min_length=10,
        max_length=3000,
        label="Comments",
        widget=forms.Textarea(
            attrs={
                "rows": 7,
                "class": "maintenance-ticket-input",
                "placeholder": (
                    "Share what is working well or what could be improved."
                ),
            }
        ),
    )

    class Meta:
        model = Feedback
        fields = ("rating", "comments")
        widgets = {
            "rating": forms.Select(
                attrs={"class": "maintenance-ticket-input"}
            ),
        }


class FeedbackResponseForm(forms.ModelForm):
    landlord_response = forms.CharField(
        min_length=3,
        max_length=2000,
        label="Response to the student",
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "class": "maintenance-ticket-input",
                "placeholder": "Respond to the student's feedback.",
            }
        ),
    )

    class Meta:
        model = Feedback
        fields = ("landlord_response",)


class MoveInForm(forms.Form):
    move_in_date = forms.DateField(
        label="Actual move-in date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def clean_move_in_date(self):
        move_in_date = self.cleaned_data["move_in_date"]
        if move_in_date > timezone.localdate():
            raise forms.ValidationError("Move-in date cannot be in the future.")
        return move_in_date

class MoveOutForm(forms.Form):
    move_out_date = forms.DateField(
        label="Actual move-out date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, move_in_date=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.move_in_date = move_in_date

    def clean_move_out_date(self):
        move_out_date = self.cleaned_data["move_out_date"]

        if move_out_date > timezone.localdate():
            raise forms.ValidationError(
                "Move-out date cannot be in the future."
            )

        if self.move_in_date and move_out_date < self.move_in_date:
            raise forms.ValidationError(
                "Move-out date cannot be earlier than the move-in date."
            )

        return move_out_date

class AllocationCancellationForm(forms.Form):
    reason = forms.CharField(
        label="Reason for cancellation",
        widget=forms.Textarea(attrs={
            "rows": 4,
            "placeholder": "Explain why you need to cancel your allocation.",
        }),
        min_length=10,
        max_length=2000,
    )


class AllocationCancellationDecisionForm(forms.Form):
    decision = forms.ChoiceField(
        choices=(
            ("APPROVED", "Approve"),
            ("REJECTED", "Reject"),
        ),
    )
    response = forms.CharField(
        label="Response to the student",
        widget=forms.Textarea(attrs={"rows": 3}),
        min_length=10,
        max_length=2000,
    )

class MoveInDeadlineExtensionForm(forms.Form):
    move_in_deadline = forms.DateField(
        label="New move-in deadline",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, current_deadline=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_deadline = current_deadline

    def clean_move_in_deadline(self):
        new_deadline = self.cleaned_data["move_in_deadline"]

        if new_deadline <= timezone.localdate():
            raise forms.ValidationError(
                "The new deadline must be a future date."
            )

        if self.current_deadline and new_deadline <= self.current_deadline:
            raise forms.ValidationError(
                "The new deadline must be later than the current deadline."
            )

        return new_deadline

class NoShowReleaseForm(forms.Form):
    confirm_release = forms.BooleanField(
        required=True,
        label="I confirm that I want to release this allocation."
    )

    reason = forms.CharField(
        label="Reason for release",
        min_length=5,
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput
    default_error_messages = {
        "invalid_image": (
            "Each gallery upload must be a valid image. Remove any corrupted "
            "or non-image files and try again."
        ),
    }

    def clean(self, data, initial=None):
        if not data:
            return []

        files = data if isinstance(data, (list, tuple)) else [data]
        cleaned_files = []
        for uploaded_file in files:
            cleaned_files.append(super().clean(uploaded_file, initial))
        return cleaned_files


class PropertyRegistrationForm(forms.ModelForm):
    additional_images = MultipleImageField(
        label="Additional gallery photographs",
        required=False,
    )

    def __init__(self, *args, landlord, **kwargs):
        super().__init__(*args, **kwargs)
        self.landlord = landlord
        self.fields["property_image"].label = "Cover photograph"
        self.fields["ownership_document"].label = (
            "Ownership evidence (title deed or other appropriate document)"
        )
        self.fields["management_authorization_document"].label = (
            "Management authorization document"
        )
        self.fields["ownership_type"].widget.attrs["class"] = (
            "maintenance-ticket-input"
        )
        for field_name in (
            "ownership_document",
            "management_authorization_document",
        ):
            self.fields[field_name].widget.attrs["accept"] = (
                ".pdf,.jpg,.jpeg,.png"
            )
            self.fields[field_name].help_text = (
                "PDF, JPG, JPEG, or PNG, up to 10 MB. Stored privately and "
                "visible only to authorized administrators."
            )

    class Meta:
        model = Property
        fields = (
            "property_name",
            "location",
            "description",
            "ownership_type",
            "ownership_document",
            "management_authorization_document",
            "property_image",
        )
        labels = {
            "property_image": "Cover photograph",
            "ownership_type": "Owner or authorized manager",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
        }

    def clean(self):
        cleaned_data = super().clean()
        ownership_type = cleaned_data.get("ownership_type")
        ownership_document = cleaned_data.get("ownership_document")
        management_document = cleaned_data.get(
            "management_authorization_document"
        )

        if (
            ownership_type == Property.OwnershipType.OWNER
            and not ownership_document
        ):
            self.add_error(
                "ownership_document",
                "Upload evidence that you own this property.",
            )
        elif (
            ownership_type == Property.OwnershipType.MANAGER
            and not management_document
        ):
            self.add_error(
                "management_authorization_document",
                "Upload authorization to manage this property.",
            )

        if ownership_type == Property.OwnershipType.OWNER and management_document:
            self.add_error(
                "management_authorization_document",
                "Upload only the document appropriate to your role.",
            )
        if (
            ownership_type == Property.OwnershipType.MANAGER
            and ownership_document
        ):
            self.add_error(
                "ownership_document",
                "Upload only the document appropriate to your role.",
            )

        property_name = cleaned_data.get("property_name")
        location = cleaned_data.get("location")

        if property_name and location:
            duplicates = Property.objects.filter(
                landlord=self.landlord,
                property_name__iexact=property_name,
                location__iexact=location,
            )
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError(
                    "You have already registered a property with this name "
                    "and location."
                )

        return cleaned_data


class PropertyImageRemovalField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return obj.image.name.rsplit("/", 1)[-1]


class PropertyUpdateForm(forms.ModelForm):
    additional_images = MultipleImageField(
        label="Add gallery photographs",
        required=False,
    )
    remove_images = PropertyImageRemovalField(
        queryset=PropertyImage.objects.none(),
        label="Remove selected gallery photographs",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, landlord, **kwargs):
        super().__init__(*args, **kwargs)
        self.landlord = landlord
        self.fields["property_image"].label = "Cover photograph"
        self.fields["remove_images"].queryset = self.instance.images.all()

    class Meta:
        model = Property
        fields = (
            "property_name",
            "location",
            "description",
            "property_image",
        )
        labels = {
            "property_image": "Cover photograph",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
        }

    def clean(self):
        cleaned_data = super().clean()
        property_name = cleaned_data.get("property_name")
        location = cleaned_data.get("location")

        if property_name and location:
            duplicates = Property.objects.filter(
                landlord=self.landlord,
                property_name__iexact=property_name,
                location__iexact=location,
            ).exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError(
                    "You have already registered a property with this name "
                    "and location."
                )

        return cleaned_data


class RoomRegistrationForm(forms.ModelForm):
    monthly_rent = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        widget=forms.NumberInput(
            attrs={
                "class": "maintenance-ticket-input",
                "min": "0.01",
                "step": "0.01",
            }
        ),
    )

    class Meta:
        model = Room
        fields = (
            "property",
            "room_number",
            "category",
            "capacity",
            "monthly_rent",
            "rent_due_day",
            "room_image",
        )
        labels = {
            "monthly_rent": "Monthly rent amount",
            "rent_due_day": "Rent due day of each month (1-28)",
        }
        widgets = {
            "rent_due_day": forms.NumberInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "min": 1,
                    "max": 28,
                }
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["property"].queryset = Property.objects.filter(
            landlord=user,
            approval_status=Property.ApprovalStatus.APPROVED,
        )
        self.fields["property"].empty_label = "Select an approved property"
        self.fields["property"].help_text = (
            "Only approved properties owned by you are available."
        )

    def clean_room_number(self):
        room_number = self.cleaned_data["room_number"]
        property_instance = self.cleaned_data.get("property")
        if property_instance and Room.objects.filter(
            property=property_instance,
            room_number=room_number,
        ).exists():
            raise forms.ValidationError(
                "A room with this number already exists in this property."
            )
        return room_number


class RoomUpdateForm(forms.ModelForm):
    monthly_rent = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    rent_due_day = forms.IntegerField(
        min_value=1,
        max_value=28,
        widget=forms.NumberInput(
            attrs={
                "class": "maintenance-ticket-input",
                "min": 1,
                "max": 28,
            }
        ),
    )

    class Meta:
        model = Room
        fields = (
            "room_number",
            "category",
            "capacity",
            "monthly_rent",
            "rent_due_day",
            "status",
            "room_image",
        )
        labels = {
            "monthly_rent": "Monthly rent amount",
            "rent_due_day": "Rent due day of each month (1-28)",
        }

    def clean_capacity(self):
        capacity = self.cleaned_data["capacity"]
        active_allocation_count = Allocation.objects.filter(
            room=self.instance,
            active_student__isnull=False,
        ).count()
        if capacity < active_allocation_count:
            raise forms.ValidationError(
                "Capacity cannot be lower than the number of active room allocations."
            )
        return capacity

    def clean_room_number(self):
        room_number = self.cleaned_data["room_number"]
        if Room.objects.filter(
            property=self.instance.property,
            room_number=room_number,
        ).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(
                "A room with this number already exists in this property."
            )
        return room_number


class RentPaymentForm(forms.ModelForm):
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        widget=forms.NumberInput(
            attrs={
                "class": "maintenance-ticket-input",
                "min": "0.01",
                "step": "0.01",
            }
        ),
    )

    class Meta:
        model = RentPayment
        fields = ("amount", "payment_date", "method", "reference_number")
        widgets = {
            "payment_date": forms.DateInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "type": "date",
                }
            ),
            "method": forms.Select(
                attrs={"class": "maintenance-ticket-input"}
            ),
            "reference_number": forms.TextInput(
                attrs={
                    "class": "maintenance-ticket-input",
                    "maxlength": 128,
                }
            ),
        }

    def __init__(self, *args, remaining_balance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.remaining_balance = remaining_balance
        self.fields["payment_date"].initial = timezone.localdate

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if (
            self.remaining_balance is not None
            and amount > self.remaining_balance
        ):
            raise forms.ValidationError(
                "Payment cannot exceed the outstanding balance of {}."
                .format(self.remaining_balance)
            )
        return amount
