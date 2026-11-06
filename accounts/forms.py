from django import forms
from django.db import transaction

from .models import StudentProfile, User


class StudentProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()

    class Meta:
        model = StudentProfile
        fields = ("contact_phone", "programme", "year_of_study")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user
        self.fields["first_name"].initial = user.first_name
        self.fields["last_name"].initial = user.last_name
        self.fields["email"].initial = user.email
        self.order_fields(
            (
                "first_name",
                "last_name",
                "email",
                "contact_phone",
                "programme",
                "year_of_study",
            )
        )

    def clean_email(self):
        email = self.cleaned_data["email"]
        existing_users = User.objects.filter(email=email).exclude(
            pk=self.instance.user_id
        )
        if existing_users.exists():
            raise forms.ValidationError("This email address is already in use.")
        return email

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        user.email = self.cleaned_data["email"]

        if commit:
            with transaction.atomic():
                user.save(update_fields=("first_name", "last_name", "email"))
                profile.save()
                self.save_m2m()
        return profile
