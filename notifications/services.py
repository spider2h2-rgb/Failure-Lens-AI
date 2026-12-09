from .models import Notification


def notify(recipient, title, body, *, product=False):
    if product:
        preferences = getattr(recipient, "preferences", None)
        if preferences is not None and not preferences.product_notifications:
            return None
    return Notification.objects.create(recipient=recipient, title=title, body=body)
