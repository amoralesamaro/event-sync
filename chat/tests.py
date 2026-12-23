import json

from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from EventSync.asgi import application
from event.models import Category, Event

from .models import Chat, ChatMessage


def make_chat():
    """A visitor and an organizer share a chat. The outsider has an account but isn't in it."""
    organizer, visitor, outsider = (
        User.objects.create_user(name, password="chat-test-only")
        for name in ("organizer", "visitor", "outsider")
    )
    event = Event.objects.create(
        name="Downtown Live",
        category=Category.objects.create(name="Music"),
        location="Bo Diddley Plaza",
        price=10,
        event_date=timezone.localdate(),
        event_time=timezone.now().time(),
        created_by=organizer,
    )
    chat = Chat.objects.create(event=event)
    chat.members.add(organizer, visitor)
    return chat, organizer, visitor, outsider


class ChatPageTests(TestCase):
    def setUp(self):
        self.chat, self.organizer, self.visitor, self.outsider = make_chat()
        ChatMessage.objects.create(
            conversation=self.chat, created_by=self.visitor, content="Is parking free?"
        )
        self.url = reverse("chat:detail", args=[self.chat.pk])

    def test_members_can_read_and_reply(self):
        self.client.force_login(self.organizer)
        self.assertContains(self.client.get(self.url), "Is parking free?")
        self.assertRedirects(self.client.post(self.url, {"content": "Yes, it is."}), self.url)
        reply = self.chat.messages.get(content="Yes, it is.")
        self.assertEqual(reply.created_by, self.organizer)

    def test_other_users_cannot_read_or_post(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"content": "Hello"}).status_code, 404)
        self.assertEqual(self.chat.messages.count(), 1)

    def test_signed_out_visitors_are_sent_to_login(self):
        self.assertRedirects(
            self.client.get(self.url),
            f"{settings.LOGIN_URL}?next={self.url}",
            fetch_redirect_response=False,
        )


class ChatSocketTests(TransactionTestCase):
    """Connect through the full ASGI app, using the same session cookie as a browser."""

    def setUp(self):
        self.chat, self.organizer, self.visitor, self.outsider = make_chat()

    async def open(self, user=None, origin="http://localhost"):
        headers = [(b"host", b"localhost"), (b"origin", origin.encode())]
        if user:
            client = Client()
            await sync_to_async(client.force_login)(user)
            session = client.cookies[settings.SESSION_COOKIE_NAME].value
            headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={session}".encode()))
        socket = WebsocketCommunicator(application, f"/ws/chat/{self.chat.pk}/", headers=headers)
        connected, _ = await socket.connect()
        return socket, connected

    async def assertRefused(self, *args, **kwargs):
        socket, connected = await self.open(*args, **kwargs)
        await socket.disconnect()
        self.assertFalse(connected)

    async def test_signed_out_visitors_cannot_connect(self):
        await self.assertRefused()

    async def test_other_users_cannot_connect(self):
        await self.assertRefused(self.outsider)

    async def test_other_websites_cannot_connect(self):
        await self.assertRefused(self.visitor, origin="https://example.com")

    async def test_message_is_saved_and_sent_to_both_members(self):
        visitor, visitor_connected = await self.open(self.visitor)
        organizer, organizer_connected = await self.open(self.organizer)
        self.assertTrue(visitor_connected and organizer_connected)

        await visitor.send_json_to({"message": "Is parking free?"})
        for socket in (visitor, organizer):
            received = await socket.receive_json_from()
            self.assertEqual(received["message"], "Is parking free?")
            self.assertEqual(received["username"], "visitor")

        saved = await ChatMessage.objects.select_related("created_by").aget()
        self.assertEqual(
            (saved.conversation_id, saved.created_by, saved.content),
            (self.chat.pk, self.visitor, "Is parking free?"),
        )
        await visitor.disconnect()
        await organizer.disconnect()

    async def test_sender_comes_from_the_session(self):
        socket, _ = await self.open(self.visitor)
        await socket.send_json_to({"message": "Free tickets!", "username": "organizer"})
        self.assertEqual((await socket.receive_json_from())["username"], "visitor")
        await socket.disconnect()

    async def test_blank_and_malformed_messages_are_ignored(self):
        socket, _ = await self.open(self.visitor)
        for text in ("not json", "[]", "{}", json.dumps({"message": "  "}), json.dumps({"message": 5})):
            await socket.send_to(text_data=text)
        self.assertTrue(await socket.receive_nothing())
        self.assertEqual(await ChatMessage.objects.acount(), 0)
        await socket.disconnect()
