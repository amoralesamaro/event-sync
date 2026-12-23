# EventSync

EventSync is a Django prototype for hosting and finding events. An organizer can publish an event, and a visitor can filter listings by category, message the organizer and add tickets to a cart.

## How it works

- [Event search](event/views.py) combines category filters with a search across event names and descriptions.
- [Chat](chat/consumers.py) uses Django Channels and WebSockets to send messages to everyone in a conversation.
- [Checkout](cart/views.py) uses the cart total, including tax, to create a Stripe PaymentIntent. Use Stripe test mode for this prototype.

## Run locally

From the repository root on macOS or Linux, create a virtual environment and copy the [configuration template](.env.example).

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `SECRET_KEY` in `.env` to a unique local value. Keep `DEBUG=True` for local development and include `127.0.0.1` in `ALLOWED_HOSTS`. Leave the two Stripe settings blank unless you’re trying checkout. For checkout, set `STRIPE_SECRET_KEY` and `STRIPE_PUBLISHABLE_KEY` to your Stripe test keys.

```sh
python manage.py check
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
daphne -b 127.0.0.1 -p 8000 EventSync.asgi:application
```

Daphne serves both HTTP and WebSocket connections. Local development uses SQLite and an in-memory channel layer.

## Try it

1. Sign in at [Django admin](http://127.0.0.1:8000/admin/) with the superuser you created. Add a category and an event.
2. Open [Browse events](http://127.0.0.1:8000/event/events/) and search for a word in the event name.
3. In a second browser session, [register another user](http://127.0.0.1:8000/registration/), sign in and select **Contact seller** on the event page to message the organizer.
