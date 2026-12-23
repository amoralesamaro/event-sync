import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils.formats import date_format
from django.utils.timezone import localtime

from .forms import ChatMessageForm
from .models import Chat


class ChatConsumer(AsyncWebsocketConsumer):
    """Live messages between the members of one chat."""

    async def connect(self):
        self.user = self.scope["user"]
        self.chat_id = self.scope["url_route"]["kwargs"]["chat_id"]
        self.group_name = f"chat_{self.chat_id}"

        if not await self.is_member():
            await self.close()
            return
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        try:
            content = json.loads(text_data)["message"]
        except (KeyError, TypeError, ValueError):
            return
        if not isinstance(content, str):
            return
        message = await self.save_message(content)
        if message is None:
            return
        # The sender and time come from the saved message, never from the browser.
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "chat_message",
                "message": message.content,
                "username": self.user.username,
                "created_at": date_format(localtime(message.created_at), "DATETIME_FORMAT"),
            },
        )

    async def chat_message(self, event):
        await self.send(
            text_data=json.dumps(
                {key: event[key] for key in ("message", "username", "created_at")}
            )
        )

    @database_sync_to_async
    def is_member(self):
        return (
            self.user.is_authenticated
            and Chat.objects.filter(pk=self.chat_id, members=self.user.pk).exists()
        )

    @database_sync_to_async
    def save_message(self, content):
        form = ChatMessageForm({"content": content})
        if not form.is_valid():
            return None
        message = form.save(commit=False)
        message.conversation_id = self.chat_id
        message.created_by_id = self.user.pk
        message.save()
        return message
