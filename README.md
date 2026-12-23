# EventSync

EventSync is a Django prototype for finding and hosting local events. Visitors can [search by keyword and category](event/views.py), [chat with organizers](chat/consumers.py) over WebSockets and buy tickets in Stripe test mode.

![EventSync showing four sample events in Gainesville with dates, venues and ticket prices](docs/events.png)

## How checkout works

A $10 ticket costs $10.70 after the demo’s 7% tax. The organizer receives a $10 credit in the app. [Checkout](cart/payments.py) saves the price and organizer for each ticket and calculates the total on the server.

Only a verified Stripe success event matching the order can confirm it. The order and wallet credits update in one database transaction, so a repeated notification can’t credit the organizer twice. The return page only displays the order status.

## How chat works

Only the people in a chat can open its page or [connect to it](chat/consumers.py). The server takes the sender from the signed-in session and saves each message before delivering it, so the conversation is still there after a refresh.

## Run the demo

Use Python 3.12 on macOS or Linux. From the repository root, run the following commands.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `SECRET_KEY` to a unique local value in `.env`. Keep `DEBUG=True` and leave the Stripe settings blank for the walkthrough. The demo uses SQLite and an in-memory channel layer.

```sh
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_demo
python manage.py test
daphne -b 127.0.0.1 -p 8000 EventSync.asgi:application
```

1. [Browse events](http://127.0.0.1:8000/event/events/). Choose **Music** under **Filters** and search for **Downtown**. The [demo command](event/management/commands/seed_demo.py) adds four fictional Gainesville events and can be run again without duplicating them.
2. [Register](http://127.0.0.1:8000/registration/), sign in and add **Downtown Live** to your cart. Check the $10.70 total. The payment form stays disabled until Stripe test mode is configured.
3. To try chat, create your own event. In a second browser session, register another user and select **Contact seller** on that event. The sample organizer has no login.

The [checkout tests](cart/tests.py) use signed sample events and mock Stripe API calls. The [chat tests](chat/tests.py) check who can connect, who a message comes from and that it’s saved. [GitHub Actions](https://github.com/amoralesamaro/event-sync/actions/workflows/tests.yml) also checks migrations and runs the [search and demo tests](event/tests.py).

## Optional Stripe test checkout

Use Stripe test keys only. Set `STRIPE_SECRET_KEY` and `STRIPE_PUBLISHABLE_KEY` in `.env`. In a separate terminal, sign in to the [Stripe CLI](https://docs.stripe.com/stripe-cli) and [forward the checkout events](https://docs.stripe.com/webhooks) to Django.

```sh
stripe listen --events payment_intent.succeeded,payment_intent.payment_failed,payment_intent.canceled \
  --forward-to http://127.0.0.1:8000/cart/webhook/
```

Copy the listener’s signing secret into `STRIPE_WEBHOOK_SECRET` in `.env` and restart Daphne. Keep the listener running and use a [Stripe test card](https://docs.stripe.com/testing). If the return page is waiting for confirmation, refresh it after the webhook arrives. You can resume an open checkout or cancel it from the cart to edit tickets.
