from datetime import date
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Event


@override_settings(STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage")
class SearchTests(TestCase):
    def test_search_intersects_category_and_excludes_sold_events(self):
        host = User.objects.create_user("host")
        music = Category.objects.create(name="Music")
        arts = Category.objects.create(name="Art")
        for name, category, sold in [
            ("Jazz night", music, False), ("Jazz portraits", arts, False),
            ("Piano recital", music, False), ("Jazz jam", music, True),
        ]:
            Event.objects.create(name=name, category=category, is_sold=sold,
                                 price=10, created_by=host, event_date=date(2030, 5, 9))
        response = self.client.get(reverse("event:browse_events"), {"query": "JAZZ", "category": music.pk})
        self.assertEqual([e.name for e in response.context["events"]], ["Jazz night"])

    def test_non_numeric_category_does_not_break_browsing(self):
        response = self.client.get(reverse("event:browse_events"), {"category": "music"})
        self.assertEqual(response.status_code, 200)


class DemoTests(TestCase):
    @override_settings(DEBUG=True)
    def test_demo_can_be_run_twice_and_has_no_login(self):
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Event.objects.count(), 4)
        self.assertEqual(Category.objects.count(), 4)
        self.assertEqual(Event.objects.get(name="Downtown Live").price, 10)
        host = User.objects.get(username="eventsync-demo")
        self.assertFalse(host.is_active)
        self.assertFalse(host.has_usable_password())
        for event in Event.objects.all():
            self.assertTrue(event.image.storage.exists(event.image.name))

    @override_settings(DEBUG=False)
    def test_demo_requires_debug(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=StringIO())
        self.assertFalse(Event.objects.exists())
