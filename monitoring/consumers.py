import asyncio
from contextlib import suppress

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from accounts.socket_sessions import authorized_socket_user

from .services import owned_devices, snapshot


@database_sync_to_async
def load_snapshot(session_key, user_id, device_id):
    user = authorized_socket_user(session_key, user_id)
    if user is None:
        return None
    device = owned_devices(user).filter(pk=device_id).first()
    return snapshot(device) if device else None


class TelemetryConsumer(AsyncJsonWebsocketConsumer):
    poll_task = None

    async def connect(self):
        if not self.scope["user"].is_authenticated:
            await self.close(code=4401)
            return
        self.session_key = self.scope["session"].session_key
        self.user_id = self.scope["user"].pk
        self.device_id = self.scope["url_route"]["kwargs"]["pk"]
        initial = await self.snapshot()
        if initial is None:
            await self.close(code=4403)
            return
        await self.accept()
        await self.send_json({"event": "telemetry.snapshot", **initial})
        self.poll_task = asyncio.create_task(self.updates(initial))

    async def snapshot(self):
        return await load_snapshot(self.session_key, self.user_id, self.device_id)

    async def updates(self, previous):
        while True:
            await asyncio.sleep(4)
            current = await self.snapshot()
            if current is None:
                await self.close(code=4403)
                return
            if current != previous:
                await self.send_json({"event": "telemetry.snapshot", **current})
                previous = current

    async def disconnect(self, close_code):
        if self.poll_task is not None:
            self.poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.poll_task
