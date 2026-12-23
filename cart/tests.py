import hashlib
import hmac
import json
import time
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from event.models import Category, Event, Wallet
from .models import Cart, CartItem


@override_settings(
    STRIPE_SECRET_KEY="sk_test_placeholder",
    STRIPE_PUBLISHABLE_KEY="pk_test_placeholder",
    STRIPE_WEBHOOK_SECRET="whsec_local_test",
)
class CheckoutTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user("buyer")
        self.host = User.objects.create_user("host")
        self.ticket = Event.objects.create(
            name="Evening jazz", category=Category.objects.create(name="Music"),
            created_by=self.host, price=Decimal("10.00"), event_date=date(2030, 5, 7),
        )
        self.cart, _ = Cart.objects.get_or_create(user=self.buyer)
        self.line = CartItem.objects.create(cart=self.cart, event=self.ticket)
        self.client.force_login(self.buyer)
        self.create = reverse("cart:create_payment_intent")

    def begin(self, cents=1070):
        with patch("stripe.PaymentIntent.create") as create:
            create.return_value.id = "pi_sample"
            create.return_value.client_secret = "sample_secret"
            response = self.client.post(self.create, {"amount_cents": cents})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(create.call_args.kwargs["amount"], cents)
            self.assertEqual(create.call_args.kwargs["currency"], "usd")
            self.assertTrue(create.call_args.kwargs["idempotency_key"])
            self.assertEqual(response.json()["client_secret"], "sample_secret")

    def deliver(self, kind="succeeded", event_id="evt_first", valid=True, live=False, **changes):
        # Synthetic payloads go through the real Stripe SDK signature check.
        intent = {
            "object": "payment_intent", "id": "pi_sample",
            "status": "requires_payment_method" if kind == "payment_failed" else kind,
            "metadata": {"cart_id": str(self.cart.pk)}, "currency": "usd",
            "amount": 1070, "amount_received": 1070 if kind == "succeeded" else 0,
            **changes,
        }
        body = json.dumps({
            "id": event_id, "object": "event", "type": f"payment_intent.{kind}",
            "livemode": live, "data": {"object": intent},
        })
        stamp = int(time.time())
        signature = hmac.new(b"whsec_local_test", f"{stamp}.{body}".encode(), hashlib.sha256)
        return Client(enforce_csrf_checks=True).post(
            reverse("cart:stripe_webhook"), body, content_type="application/json",
            HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={signature.hexdigest() if valid else 'invalid'}",
        )

    def assert_unpaid(self):
        self.cart.refresh_from_db()
        self.assertTrue(self.cart.active)
        self.assertNotEqual(self.cart.payment_status, "confirmed")
        self.assertFalse(Wallet.objects.filter(user=self.host, balance__gt=0).exists())

    def test_return_page_never_confirms_a_payment(self):
        self.begin()
        for _ in range(2):
            response = self.client.get(reverse("cart:thank_you"), {"payment_intent": "pi_sample"})
            self.assertContains(response, "Waiting for confirmation")
        self.assert_unpaid()

    def test_totals_in_cents(self):
        self.assertEqual(self.cart.tax_amount, Decimal("0.70"))
        self.assertEqual(self.cart.total_with_tax, Decimal("10.70"))
        self.ticket.price = Decimal("0.50")
        self.ticket.save()
        self.assertEqual(self.cart.total_with_tax, Decimal("0.54"))

    def test_checkout_requires_csrf_and_post(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.buyer)
        self.assertEqual(client.post(self.create).status_code, 403)
        self.assertEqual(client.get(self.create).status_code, 405)

    def test_success_and_repeated_delivery_credit_only_ticket_subtotal_once(self):
        self.begin()
        for event_id in ("evt_first", "evt_first", "evt_second"):
            self.assertEqual(self.deliver(event_id=event_id).status_code, 200)
        self.deliver("payment_failed")
        self.cart.refresh_from_db()
        self.assertFalse(self.cart.active)
        self.assertEqual(self.cart.payment_status, "confirmed")
        self.assertEqual(Wallet.objects.get(user=self.host).balance, Decimal("10.00"))
        self.assertContains(self.client.get(reverse("cart:thank_you"),
                                            {"payment_intent": "pi_sample"}), "Payment confirmed")
        self.client.force_login(self.host)
        self.assertNotContains(self.client.get(reverse("cart:thank_you"),
                                               {"payment_intent": "pi_sample"}), "Payment confirmed")

    def test_pending_and_failed_do_not_credit_then_retry_can_succeed(self):
        self.begin()
        for kind in ("processing", "payment_failed"):
            self.assertEqual(self.deliver(kind).status_code, 200)
            self.assert_unpaid()
        self.assertEqual(self.deliver().status_code, 200)
        self.assertEqual(Wallet.objects.get(user=self.host).balance, Decimal("10.00"))

    def test_invalid_signature_or_mismatched_payment_does_nothing(self):
        self.begin()
        self.assertEqual(self.deliver(valid=False).status_code, 400)
        for change in ({"live": True}, {"currency": "eur"}, {"amount_received": 900}, {"amount": 2000},
                       {"status": "processing"}, {"id": "pi_other"}, {"metadata": {}}):
            self.deliver(**change)
            self.assert_unpaid()

    def test_price_change_does_not_change_frozen_order_or_wallet(self):
        self.begin()
        self.ticket.price = Decimal("24.00")
        self.ticket.save()
        self.client.post(reverse("cart:delete_from_cart", args=[self.line.pk]))
        self.client.post(reverse("cart:add_to_cart", args=[self.ticket.pk]))
        self.assertEqual(self.cart.items.get().quantity, 1)
        self.deliver()
        self.assertEqual(self.ticket.calculate_revenue(), Decimal("10.00"))
        self.assertEqual(Wallet.objects.get(user=self.host).balance, Decimal("10.00"))
        self.client.post(reverse("cart:add_to_cart", args=[self.ticket.pk]))
        self.assertEqual(Cart.objects.get(user=self.buyer, active=True).total_cost, Decimal("24.00"))

    def test_second_visit_reuses_intent(self):
        self.begin()
        with patch("stripe.PaymentIntent.retrieve") as retrieve, patch("stripe.PaymentIntent.create") as create:
            retrieve.return_value.client_secret = "sample_secret"
            retrieve.return_value.status = "requires_payment_method"
            retrieve.return_value.amount = 1070
            retrieve.return_value.currency = "usd"
            reply = self.client.post(self.create, {"amount_cents": 1070})
            self.assertEqual(reply.json()["client_secret"], "sample_secret")
            create.assert_not_called()

    @override_settings(STRIPE_WEBHOOK_SECRET="")
    def test_unconfigured_checkout_is_disabled(self):
        with patch("stripe.PaymentIntent.create") as create:
            self.assertEqual(self.client.post(self.create).status_code, 503)
            create.assert_not_called()
        self.assertEqual(self.deliver().status_code, 503)
        self.assert_unpaid()

    def test_displayed_total_must_match_server_before_creating_or_resuming(self):
        with patch("stripe.PaymentIntent.create") as create:
            for data in ({}, {"amount_cents": 100}):
                self.assertEqual(self.client.post(self.create, data).status_code, 409)
            create.assert_not_called()
        self.begin()
        with patch("stripe.PaymentIntent.retrieve") as retrieve:
            self.assertEqual(self.client.post(self.create, {"amount_cents": 100}).status_code, 409)
            retrieve.assert_not_called()

    def test_canceled_intent_releases_tickets_and_ignores_late_delivery(self):
        self.begin()
        self.assertEqual(self.deliver("canceled").status_code, 200)
        self.deliver()
        self.assert_unpaid()
        self.line.refresh_from_db()
        self.assertIsNone(self.cart.payment_intent_id)
        self.assertIsNone(self.line.unit_price)
        self.client.post(reverse("cart:delete_from_cart", args=[self.line.pk]))
        self.assertFalse(self.cart.items.exists())

    def test_each_organizer_receives_only_their_own_ticket_sales(self):
        second = User.objects.create_user("second")
        extra = Event.objects.create(
            name="Quartet", category=self.ticket.category, created_by=second,
            price=Decimal("2.50"), event_date=self.ticket.event_date,
        )
        CartItem.objects.create(cart=self.cart, event=extra, quantity=2)
        self.begin(cents=1605)
        for _ in range(2):
            response = self.deliver(amount=1605, amount_received=1605)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(Wallet.objects.get(user=self.host).balance, Decimal("10.00"))
        self.assertEqual(Wallet.objects.get(user=second).balance, Decimal("5.00"))

    def test_wallet_error_rolls_back_confirmation_and_allows_redelivery(self):
        self.begin()
        with patch.object(Wallet.objects, "get_or_create", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                self.deliver()
        self.assert_unpaid()
        self.deliver()
        self.assertEqual(Wallet.objects.get(user=self.host).balance, Decimal("10.00"))

    @override_settings(STRIPE_SECRET_KEY="")
    def test_cart_and_checkout_show_consistent_total_without_keys(self):
        cart = self.client.get(reverse("cart:view_cart"))
        checkout = self.client.get(reverse("cart:checkout"))
        self.assertContains(cart, "$10.70")
        self.assertContains(checkout, "$10.70")
        self.assertContains(checkout, "Stripe test mode is unavailable")
        self.assertNotContains(checkout, "js.stripe.com")

    def test_removing_listing_preserves_credit_and_portal_balance(self):
        self.begin()
        self.ticket.delete()
        self.assertEqual(self.deliver().status_code, 200)
        self.client.force_login(self.host)
        self.assertContains(self.client.get(reverse("portal:index")), "$10.00")

    def test_cancel_requires_stripe_confirmation_before_editing(self):
        self.begin()
        with patch("stripe.PaymentIntent.cancel") as cancel:
            cancel.return_value.status = "processing"
            self.client.post(reverse("cart:cancel_checkout"))
            self.cart.refresh_from_db()
            self.assertEqual(self.cart.payment_intent_id, "pi_sample")
            cancel.return_value.status = "canceled"
            self.client.post(reverse("cart:cancel_checkout"))
            self.cart.refresh_from_db()
            self.assertIsNone(self.cart.payment_intent_id)
        self.assert_unpaid()
