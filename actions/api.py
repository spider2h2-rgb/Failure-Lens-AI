import json
import re
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from devices.api_auth import authorize_collector
from devices.credentials import enabled_enrollments, verifies

from .models import ActionProposal, CollectorGrant
from .services import REMOTE, allowed_approver, store_receipt

CODES = {"executed", "identity_changed", "access_denied", "not_allowed", "uncertain", "failed"}


def decode(stream):
    body = stream.read(16_385) if stream else b""
    try:
        if len(body) > 16_384:
            raise ValueError
        data = json.loads(body)
        capabilities, receipts = data["capabilities"], data["receipts"]
        if not isinstance(capabilities, list) or len(capabilities) > 8 or not isinstance(receipts, list) or len(receipts) > 12:
            raise ValueError
        grants, results = {}, {}
        for grant in capabilities:
            identifier = UUID(grant["id"])
            label = grant["label"]
            if (
                grant["kind"] not in REMOTE or not re.fullmatch("[a-f0-9]{64}", grant["fingerprint"])
                or not isinstance(label, str) or not 0 < len(label) <= 90 or not label.isprintable()
            ):
                raise ValueError
            grants[identifier] = {key: grant[key] for key in ("kind", "label", "fingerprint")}
        for receipt in receipts:
            if receipt["status"] not in CODES:
                raise ValueError
            results[UUID(receipt["id"])] = receipt["status"]
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, RecursionError):
        return None
    return grants, results


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def poll(request, pk):
    device, secret, denied = authorize_collector(request, pk)
    if denied:
        return denied
    payload = decode(request.stream)
    if payload is None:
        return Response({"detail": "Invalid action poll."}, status=422)
    grants, receipts = payload
    now = timezone.now()
    with transaction.atomic():
        device = enabled_enrollments().select_for_update().filter(pk=pk).first()
        if not verifies(device, secret):
            return Response({"detail": "Device authorization changed."}, status=401)
        ready = CollectorGrant.objects.filter(device=device)
        if ready.filter(last_seen_at__gt=now - timedelta(seconds=2)).exists():
            return Response({"detail": "Retry later."}, status=429, headers={"Retry-After": "2"})
        ready.exclude(grant_id__in=grants).delete()
        for identifier, metadata in grants.items():
            CollectorGrant.objects.update_or_create(device=device, grant_id=identifier, defaults={
                **metadata, "last_seen_at": now,
            })
        for action in ActionProposal.objects.select_for_update().filter(device=device, pk__in=receipts, status="dispatched"):
            store_receipt(action, receipts[action.pk])
        command = None
        available = ActionProposal.objects.select_for_update().filter(
            device=device, status="approved", kind__in=REMOTE, expires_at__gt=now,
        ).order_by("decided_at")[:12]
        for proposal in available:
            grant_id = UUID(proposal.parameters["grant"])
            grant = grants.get(grant_id)
            if not grant or grant["kind"] != proposal.kind or grant["fingerprint"] != proposal.parameters["fingerprint"]:
                continue
            if not allowed_approver(proposal):
                continue
            proposal.status = "dispatched"
            proposal.save(update_fields=["status"])
            command = {"id": str(proposal.pk), "grant": str(grant_id), "kind": proposal.kind,
                       "fingerprint": grant["fingerprint"], "expires_at": proposal.expires_at.isoformat()}
            break
    return Response({"command": command, "acknowledged": [str(pk) for pk in receipts]})
