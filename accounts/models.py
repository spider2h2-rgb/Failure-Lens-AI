import uuid

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models.functions import Lower


class AccountManager(UserManager):
    def _create_user(self, username, email, password, **extra_fields):
        return super()._create_user(username, email.strip().lower(), password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields["role"] = User.Role.ADMIN
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        USER = "user", "User"

    email = models.EmailField(unique=True)
    is_demo = models.BooleanField(default=False, editable=False)
    role = models.CharField(max_length=5, choices=Role, default=Role.USER, db_index=True)
    objects = AccountManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("username"), name="account_username_lower_unique"),
            models.UniqueConstraint(Lower("email"), name="account_email_lower_unique"),
        ]

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_platform_admin(self):
        return self.is_active and self.role == self.Role.ADMIN


class UserProfile(models.Model):
    user = models.OneToOneField(User, related_name="profile", on_delete=models.CASCADE)
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class UserPreferences(models.Model):
    class Theme(models.TextChoices):
        SYSTEM = "system", "System"
        DARK = "dark", "Dark"
        LIGHT = "light", "Light"

    user = models.OneToOneField(User, related_name="preferences", on_delete=models.CASCADE)
    theme = models.CharField(max_length=6, choices=Theme, default=Theme.SYSTEM)
    product_notifications = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)


class ActiveSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, related_name="active_sessions", on_delete=models.CASCADE)
    browser = models.CharField(max_length=120)
    signed_in_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["user", "expires_at"])]


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    window_started_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)

