from io import BytesIO
from uuid import uuid4

from django import forms
from django.contrib.auth.forms import PasswordResetForm, UserCreationForm
from django.core.files.base import ContentFile
from django.core.validators import RegexValidator
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import User, UserPreferences

username_validator = RegexValidator(
    r"^[a-zA-Z0-9_.-]+\Z", "Use letters, numbers, periods, underscores or hyphens."
)


class IdentityFields(forms.ModelForm):
    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    username = forms.CharField(
        max_length=150, validators=[username_validator],
        widget=forms.TextInput(attrs={"autocomplete": "username"}),
    )
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email"}))

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.exclude(pk=self.instance.pk).filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already in use.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.exclude(pk=self.instance.pk).filter(email__iexact=email).exists():
            raise forms.ValidationError("This email address is already in use.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        first, _, last = self.cleaned_data["full_name"].partition(" ")
        user.first_name = first
        user.last_name = last.strip()
        if commit:
            user.save()
        return user


class RegisterForm(IdentityFields, UserCreationForm):
    terms = forms.BooleanField(label="I accept the Terms of Use")

    class Meta:
        model = User
        fields = ("full_name", "username", "email", "password1", "password2", "terms")


class LoginForm(forms.Form):
    identifier = forms.CharField(
        label="Email or username", max_length=254,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none"}),
    )
    password = forms.CharField(
        strip=False, max_length=4096,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    remember = forms.BooleanField(label="Remember me", required=False)


class ProfileForm(IdentityFields):
    avatar = forms.FileField(
        label="Profile picture", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
        help_text="PNG, JPEG or WebP, up to 2 MB.",
    )
    current_password = forms.CharField(
        required=False, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text="Required when changing your email.",
    )

    class Meta:
        model = User
        fields = ("full_name", "username", "email", "avatar", "current_password")

    def clean(self):
        cleaned = super().clean()
        if "email" in cleaned and cleaned["email"] != self.instance.email:
            if not self.instance.check_password(cleaned.get("current_password") or ""):
                self.add_error("current_password", "Enter your current password to change your email.")
        return cleaned

    def clean_avatar(self):
        upload = self.cleaned_data.get("avatar")
        if not upload:
            return None
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Choose an image no larger than 2 MB.")
        try:
            with Image.open(upload) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or max(image.size) > 2048:
                    raise forms.ValidationError("Choose a supported image no larger than 2048 × 2048 pixels.")
                avatar = ImageOps.exif_transpose(image).convert("RGB")
                avatar.thumbnail((512, 512))
                clean_image = BytesIO()
                avatar.save(clean_image, "JPEG", quality=87)
                return ContentFile(clean_image.getvalue(), name=f"{uuid4().hex}.jpg")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError("Choose a valid image.") from exc


class WorkspacePasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        return (user for user in super().get_users(email) if not user.is_demo)


class PreferencesForm(forms.ModelForm):
    class Meta:
        model = UserPreferences
        fields = ("theme", "product_notifications")


class AccessForm(forms.Form):
    role = forms.ChoiceField(choices=User.Role.choices)
    is_active = forms.TypedChoiceField(
        label="Account status", choices=(("yes", "Active"), ("no", "Inactive")),
        coerce=lambda value: value == "yes",
    )
