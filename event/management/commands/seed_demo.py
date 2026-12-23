from datetime import time, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.timezone import localdate

from event.models import Category, Event


# Use the photos already included in media/events_images.
EVENTS = [
    ("Downtown Live", "Music", "Bo Diddley Plaza", 19, 10, "party.jpg"),
    ("Hawthorne Trail Ride", "Cycling", "Boulware Springs", 8, 5, "pexels-pavel-danilyuk-5807639.jpg"),
    ("Courtside Classic", "Basketball", "Depot Park", 16, 12, "pexels-pixabay-69773.jpg"),
    ("Sunset Walk", "Outdoors", "Paynes Prairie", 17, 8, "pexels-tirachard-kumtanom-112571-450062.jpg"),
]


class Command(BaseCommand):
    help = "Add four fictional Gainesville events to a local development database."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo events are only available with DEBUG=True.")
        host, created = User.objects.get_or_create(username="eventsync-demo", defaults={"is_active": False})
        if created:
            host.set_unusable_password()
            host.save(update_fields=["password"])
        elif host.is_active or host.has_usable_password():
            raise CommandError("The demo username is already in use.")
        count = 0
        for offset, (name, category, location, hour, price, photo) in enumerate(EVENTS, start=7):
            group, _ = Category.objects.get_or_create(name=category)
            _, added = Event.objects.get_or_create(
                name=name, created_by=host,
                defaults=dict(category=group, location=location, price=price,
                              event_date=localdate() + timedelta(days=offset),
                              event_time=time(hour), image="events_images/" + photo),
            )
            count += added
        self.stdout.write(f"Added {count} demo events.")
