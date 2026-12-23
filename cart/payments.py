"""Create a test-mode Stripe intent and settle each checkout at most once."""
from collections import defaultdict
from decimal import Decimal

import stripe
from django.conf import settings
from django.db import transaction
from django.db.models import F

from event.models import Wallet
from .models import Cart, CartItem


class CheckoutError(Exception):
    pass


def configured():
    return (settings.STRIPE_SECRET_KEY.startswith("sk_test_")
            and settings.STRIPE_PUBLISHABLE_KEY.startswith("pk_test_")
            and bool(settings.STRIPE_WEBHOOK_SECRET))


def quote(cart):
    lines = list(cart.items.select_related("event").order_by("pk"))
    if not lines or any(not row.event or row.event.is_sold or row.price < 0 for row in lines):
        raise CheckoutError("Check your cart for unavailable tickets.")
    subtotal = sum(row.total_price for row in lines)
    cents = int((subtotal + Cart.tax(subtotal)) * 100)
    if not 50 <= cents <= 99_999_999:
        raise CheckoutError("The total must be between $0.50 and $999,999.99.")
    return lines, cents


def snapshot(lines):
    return [(row.pk, row.event_id, row.event.created_by_id, row.price, row.quantity)
            for row in lines]


def verify_total(cents, displayed_cents):
    if str(cents) != str(displayed_cents):
        raise CheckoutError("The total has changed. Review your cart before paying.")


def start_checkout(cart, displayed_cents):
    """Only expose a client secret once this exact quote is bound to its cart."""
    if cart.payment_intent_id:
        verify_total(cart.amount_cents, displayed_cents)
        intent = stripe.PaymentIntent.retrieve(cart.payment_intent_id, api_key=settings.STRIPE_SECRET_KEY)
        if (intent.status not in ("requires_payment_method", "requires_confirmation", "requires_action")
                or intent.currency != "usd" or intent.amount != cart.amount_cents):
            raise CheckoutError("Payment status changed. Refresh your cart.")
        return intent.client_secret

    lines, cents = quote(cart)
    verify_total(cents, displayed_cents)

    # A retry of the same cart revision asks Stripe for the same intent.
    # Keep external requests outside the database transaction.
    intent = stripe.PaymentIntent.create(
        amount=cents, currency="usd", automatic_payment_methods={"enabled": True},
        metadata={"cart_id": str(cart.pk)}, api_key=settings.STRIPE_SECRET_KEY,
        idempotency_key=f"cart-{cart.pk}-{cart.updated_at.isoformat()}-{cents}",
    )
    with transaction.atomic():
        locked = Cart.objects.select_for_update().get(pk=cart.pk)
        if not locked.active or locked.updated_at != cart.updated_at:
            raise CheckoutError("Your cart changed. Refresh before paying.")
        current, total = quote(locked)
        if total != cents or snapshot(current) != snapshot(lines):
            raise CheckoutError("Your tickets changed. Review your cart before paying.")
        for item in current:
            item.unit_price = item.price
            item.organizer_id = item.event.created_by_id
        CartItem.objects.bulk_update(current, ["unit_price", "organizer"])
        locked.payment_intent_id = intent.id
        locked.amount_cents = cents
        locked.save(update_fields=["payment_intent_id", "amount_cents", "updated_at"])
    return intent.client_secret


@transaction.atomic
def release_cart(intent_id):
    """Called only after Stripe confirms that the intent is canceled."""
    if not intent_id:
        return
    cart = Cart.objects.select_for_update().filter(active=True, payment_intent_id=intent_id).first()
    if cart:
        cart.items.update(unit_price=None, organizer=None)
        cart.payment_intent_id = None
        cart.amount_cents = None
        cart.payment_status = "pending"
        cart.save(update_fields=["amount_cents", "payment_intent_id", "payment_status", "updated_at"])


@transaction.atomic
def record_payment(kind, intent):
    intent_id = intent.get("id")
    if not intent_id or intent.get("object") != "payment_intent":
        return
    cart = Cart.objects.select_for_update().filter(active=True, payment_intent_id=intent_id).first()
    if (not cart or (intent.get("metadata") or {}).get("cart_id") != str(cart.pk)
            or intent.get("currency") != "usd" or intent.get("amount") != cart.amount_cents):
        return
    if kind == "payment_intent.canceled" and intent.get("status") == "canceled":
        release_cart(intent_id)
        return
    if kind == "payment_intent.payment_failed":
        Cart.objects.filter(pk=cart.pk, active=True).update(payment_status="failed")
        return
    if (kind != "payment_intent.succeeded" or intent.get("status") != "succeeded"
            or intent.get("amount_received") != cart.amount_cents):
        return

    # Claim the transition in the same transaction as all credits. A duplicate
    # delivery (even with a different event ID) cannot pay out a second time.
    claimed = Cart.objects.filter(pk=cart.pk, active=True, payment_intent_id=intent_id).update(
        active=False, payment_status="confirmed"
    )
    if not claimed:
        return
    credits = defaultdict(Decimal)
    for item in cart.items.all():
        if item.unit_price is None or item.organizer_id is None:
            raise ValueError("Order is missing a frozen line")
        credits[item.organizer_id] += item.total_price
    subtotal = sum(credits.values(), Decimal("0"))
    if int((subtotal + Cart.tax(subtotal)) * 100) != cart.amount_cents:
        raise ValueError("Order total does not match its frozen lines")
    for organizer_id, amount in sorted(credits.items()):
        wallet, _ = Wallet.objects.get_or_create(user_id=organizer_id)
        Wallet.objects.filter(pk=wallet.pk).update(balance=F("balance") + amount)
