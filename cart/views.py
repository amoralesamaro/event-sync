import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from event.models import Event
from . import payments
from .models import Cart, CartItem


@login_required
@require_POST
@transaction.atomic
def add_to_cart(request, event_id):
    event = get_object_or_404(Event, pk=event_id, is_sold=False)
    cart, _ = Cart.objects.select_for_update().get_or_create(user=request.user, active=True)
    if cart.payment_intent_id:
        messages.info(request, "Cancel the open checkout to edit your tickets.")
        return redirect("cart:view_cart")
    item, created = CartItem.objects.get_or_create(cart=cart, event=event)
    if not created:
        item.quantity += 1
        item.save(update_fields=["quantity"])
    cart.save(update_fields=["updated_at"])
    return redirect("event:detail", pk=event_id)


@login_required
def view_cart(request):
    cart = Cart.objects.filter(user=request.user, active=True).first()
    lines = list(cart.items.select_related("event")) if cart else []
    subtotal = sum(row.total_price for row in lines)
    tax = Cart.tax(subtotal)
    return render(request, "cart/view_cart.html", {
        "cart_items": lines, "total_cost": subtotal, "tax_amount": tax,
        "total_with_tax": subtotal + tax, "locked": cart and cart.payment_intent_id,
    })


@login_required
@require_POST
@transaction.atomic
def delete_from_cart(request, cart_item_id):
    cart = Cart.objects.select_for_update().filter(user=request.user, active=True).first()
    if cart and not cart.payment_intent_id:
        cart.items.filter(pk=cart_item_id).delete()
        cart.save(update_fields=["updated_at"])
    return redirect("cart:view_cart")


@login_required
@require_POST
def cancel_checkout(request):
    cart = get_object_or_404(Cart, user=request.user, active=True)
    if cart.payment_intent_id and payments.configured():
        try:
            result = stripe.PaymentIntent.cancel(cart.payment_intent_id, api_key=settings.STRIPE_SECRET_KEY)
            if result.status == "canceled":
                payments.release_cart(cart.payment_intent_id)
        except stripe.error.StripeError:
            messages.error(request, "Could not cancel this payment. Refresh to check its status.")
    return redirect("cart:view_cart")


@login_required
@never_cache
def checkout(request):
    cart = Cart.objects.filter(user=request.user, active=True).first()
    if not cart or not cart.items.exists():
        return redirect("cart:view_cart")
    total = cart.total_with_tax
    return render(request, "cart/checkout.html", {
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY if payments.configured() else "",
        "total_with_tax": total, "amount_cents": int(total * 100),
    })


@login_required
@require_POST
@never_cache
def create_payment_intent(request):
    if not payments.configured():
        return JsonResponse({"error": "Test checkout is not configured."}, status=503)
    cart = Cart.objects.filter(user=request.user, active=True).first()
    if not cart:
        return JsonResponse({"error": "Your cart is empty."}, status=400)
    try:
        secret = payments.start_checkout(cart, request.POST.get("amount_cents"))
    except payments.CheckoutError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except stripe.error.StripeError:
        return JsonResponse({"error": "Could not start checkout. Please try again."}, status=502)
    return JsonResponse({"client_secret": secret})


@csrf_exempt
@require_POST
def stripe_webhook(request):
    # Stripe signs the exact body. This is the only endpoint outside browser CSRF protection.
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponse(status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.headers.get("Stripe-Signature", ""), settings.STRIPE_WEBHOOK_SECRET
        )
        kind = event["type"]
        intent = event["data"]["object"]
    except (ValueError, TypeError, AttributeError, KeyError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)
    if not isinstance(intent, dict) or not isinstance(kind, str):
        return HttpResponse(status=400)
    if event.get("livemode") is False and kind in {
        "payment_intent.succeeded", "payment_intent.payment_failed", "payment_intent.canceled"
    }:
        payments.record_payment(kind, intent)
    return HttpResponse(status=200)


@login_required
@require_GET
@never_cache
def thank_you(request):
    intent_id = request.GET.get("payment_intent", "")
    cart = Cart.objects.filter(user=request.user, payment_intent_id=intent_id).first()
    response = render(request, "cart/thank_you.html", {
        "status": cart.payment_status if cart else None,
    })
    response["Referrer-Policy"] = "no-referrer"
    return response
