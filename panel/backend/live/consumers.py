from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from audit.models import record
from meetings.models import Meeting


class MeetingConsumer(AsyncJsonWebsocketConsumer):
    """Live transcript, notes, status and budget level. It only sends; controls use the API."""

    group = None

    async def connect(self):
        user = self.scope["user"]
        meeting = await self._open(user) if user.is_authenticated else None
        if meeting is None:
            await self.close(code=4404)
            return
        self.group = meeting.group
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    @database_sync_to_async
    def _open(self, user):
        meeting = Meeting.objects.visible_to(user).filter(pk=self.scope["url_route"]["kwargs"]["meeting_id"]).first()
        if meeting and meeting.host_id != user.pk:
            record(user, "live.opened", f"meeting:{meeting.pk}")
        return meeting

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        pass

    async def panel_event(self, message):
        await self.send_json(message["event"])
