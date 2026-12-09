import asyncio
from contextlib import suppress
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from accounts.socket_sessions import authorized_socket_user

from .api import ActivityEventSerializer
from .services import account_activity, correlation_summaries, scoped_pipeline_events


@database_sync_to_async
def authenticated_events(session_key, user_id):
    if not authorized_socket_user(session_key, user_id):
        return None
    return ActivityEventSerializer(account_activity(user_id), many=True).data


@database_sync_to_async
def load_pipeline_batch(session_key, user_id, *, device_id=None, correlation_id=None, after=None, limit=80):
    user = authorized_socket_user(session_key, user_id)
    if user is None:
        return None, "unauthenticated"
    try:
        events = scoped_pipeline_events(
            user, device_id=device_id, correlation_id=correlation_id, after=after, limit=limit,
        )
        correlations = correlation_summaries(user, device_id=device_id)
    except (PermissionDenied, Http404, ValidationError, ValueError):
        return None, "forbidden"
    return {"events": events, "correlations": correlations}, None


class ActivityConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        if not self.scope["user"].is_authenticated:
            await self.close(code=4401)
            return
        self.session_key = self.scope["session"].session_key
        self.user_id = self.scope["user"].pk
        events = await authenticated_events(self.session_key, self.user_id)
        if events is None:
            await self.close(code=4401)
            return
        await self.accept()
        await self.send_json({"event": "activity.snapshot", "events": events})

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict) or content.get("event") != "activity.refresh":
            return
        events = await authenticated_events(self.session_key, self.user_id)
        if events is None:
            await self.close(code=4401)
            return
        await self.send_json({"event": "activity.snapshot", "events": events})


class PipelineConsumer(AsyncJsonWebsocketConsumer):
    poll_task = None

    async def connect(self):
        if not self.scope["user"].is_authenticated:
            await self.close(code=4401)
            return
        self.session_key = self.scope["session"].session_key
        self.user_id = self.scope["user"].pk
        query = parse_qs(self.scope.get("query_string", b"").decode("utf-8", errors="ignore"))
        self.device_id = (query.get("device") or [None])[0] or None
        self.correlation_id = (query.get("correlation_id") or [None])[0] or None
        self.seen_ids = set()
        self.last_timestamp = None

        payload, err = await load_pipeline_batch(
            self.session_key, self.user_id, device_id=self.device_id, correlation_id=self.correlation_id,
        )
        if err == "unauthenticated":
            await self.close(code=4401)
            return
        if err == "forbidden" or payload is None:
            await self.close(code=4403)
            return

        await self.accept()
        self._track(payload["events"])
        await self.send_json({"event": "pipeline.snapshot", **payload})
        self.poll_task = asyncio.create_task(self.poll_updates())

    def _track(self, events):
        for item in events:
            self.seen_ids.add(item["id"])
            if self.last_timestamp is None or item["timestamp"] > self.last_timestamp:
                self.last_timestamp = item["timestamp"]
        if len(self.seen_ids) > 500:
            self.seen_ids = {item["id"] for item in events[-200:]}

    async def poll_updates(self):
        while True:
            await asyncio.sleep(2)
            payload, err = await load_pipeline_batch(
                self.session_key, self.user_id,
                device_id=self.device_id, correlation_id=self.correlation_id,
                after=self.last_timestamp, limit=80,
            )
            if err == "unauthenticated":
                await self.close(code=4401)
                return
            if err == "forbidden" or payload is None:
                await self.close(code=4403)
                return
            fresh = [item for item in payload["events"] if item["id"] not in self.seen_ids]
            if fresh:
                self._track(fresh)
                await self.send_json({
                    "event": "pipeline.batch",
                    "events": fresh,
                    "correlations": payload["correlations"],
                })

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            return
        action = content.get("event")
        if action not in {"pipeline.refresh", "pipeline.filter"}:
            return
        if action == "pipeline.filter":
            self.device_id = content.get("device") or None
            self.correlation_id = content.get("correlation_id") or None
            self.seen_ids.clear()
            self.last_timestamp = None
        payload, err = await load_pipeline_batch(
            self.session_key, self.user_id, device_id=self.device_id, correlation_id=self.correlation_id,
        )
        if err == "unauthenticated":
            await self.close(code=4401)
            return
        if err == "forbidden" or payload is None:
            await self.close(code=4403)
            return
        self.seen_ids.clear()
        self.last_timestamp = None
        self._track(payload["events"])
        await self.send_json({"event": "pipeline.snapshot", **payload})

    async def disconnect(self, close_code):
        if self.poll_task is not None:
            self.poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.poll_task
