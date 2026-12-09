from datetime import timedelta
from time import monotonic, sleep

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from devices.models import DeviceRegistration
from monitoring.events import emit
from monitoring.models import PipelineEvent, TelemetryReading
from preprocessing.services import run_one


def sweep():
    now = timezone.now()
    candidates = DeviceRegistration.objects.filter(
        reported_online=True, last_seen_at__lt=now - timedelta(seconds=35)
    ).order_by("last_seen_at").values_list("id", flat=True)[:200]
    for pk in candidates:
        with transaction.atomic():
            device = DeviceRegistration.objects.select_for_update().filter(pk=pk, reported_online=True).first()
            if device and device.connection_status != "Online":
                device.reported_online = False
                device.save(update_fields=["reported_online"])
                emit(device.owner_id, "Device heartbeat", "Monitoring worker", "device.disconnected",
                     device_id=device.pk, status="offline", online=False)


def prune():
    now = timezone.now()
    for model, field, days in (
        (TelemetryReading, "received_at", settings.TELEMETRY_RETENTION_DAYS),
        (PipelineEvent, "timestamp", settings.PIPELINE_RETENTION_DAYS),
    ):
        cutoff = now - timedelta(days=days)
        old = model.objects.filter(**{f"{field}__lt": cutoff}).order_by(field).values_list("pk", flat=True)[:5000]
        model.objects.filter(pk__in=list(old)).delete()


class Command(BaseCommand):
    help = "Run queued preprocessing and maintain telemetry retention and device heartbeat status."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run one job and one maintenance pass.")

    def handle(self, *args, **options):
        next_sweep = next_prune = 0
        try:
            while True:
                now = monotonic()
                if now >= next_sweep:
                    sweep()
                    next_sweep = now + 15
                if now >= next_prune:
                    prune()
                    next_prune = now + 300
                completed = run_one()
                if options["once"]:
                    self.stdout.write("Maintenance complete." + (" Processed one queued job." if completed else ""))
                    return
                if not completed:
                    sleep(3)
        except KeyboardInterrupt:
            self.stdout.write("Monitoring worker stopped.")
