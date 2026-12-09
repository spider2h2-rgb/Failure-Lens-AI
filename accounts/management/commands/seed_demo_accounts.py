from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User, UserPreferences, UserProfile
from accounts.services import DEMO_ACCOUNTS
from notifications.models import Notification


class Command(BaseCommand):
    help = "Create the two explicitly enabled local demo accounts."

    def handle(self, *args, **options):
        if not settings.ENABLE_DEMO_ACCOUNTS:
            raise CommandError("Set APP_ENV=local, DJANGO_DEBUG=true and ENABLE_DEMO_ACCOUNTS=true.")
        with transaction.atomic():
            for role, (username, email, password) in DEMO_ACCOUNTS.items():
                account = User.objects.filter(email__iexact=email).first()
                if account and (not account.is_demo or account.username != username or account.role != role):
                    raise CommandError(f"An existing account conflicts with {username}.")
                if account is None:
                    if User.objects.filter(username__iexact=username).exists():
                        raise CommandError(f"The username {username} is already in use.")
                    account = User.objects.create_user(
                        username=username, email=email, role=role, first_name="Demo",
                        last_name=User.Role(role).label, password=password, is_demo=True,
                    )
                    Notification.objects.create(
                        recipient=account, title="Local demo account ready",
                        body="This account is available in explicitly enabled local development.",
                    )
                elif not account.is_active or not account.check_password(password):
                    account.is_active = True
                    account.set_password(password)
                    account.save(update_fields=["is_active", "password"])
                UserProfile.objects.get_or_create(user=account)
                UserPreferences.objects.get_or_create(user=account)
        self.stdout.write(self.style.SUCCESS("Both local demo accounts are ready."))
