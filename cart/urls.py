from django.urls import path
from . import views

app_name = "cart"


urlpatterns = [
    path("add/<int:event_id>/", views.add_to_cart, name="add_to_cart"),
    path("", views.view_cart, name="view_cart"),
    path("delete/<int:cart_item_id>/", views.delete_from_cart, name="delete_from_cart"),
    path("checkout/", views.checkout, name="checkout"),
    path(
        "create-payment-intent/",
        views.create_payment_intent,
        name="create_payment_intent",
    ),
    path("webhook/", views.stripe_webhook, name="stripe_webhook"),
    path("cancel-checkout/", views.cancel_checkout, name="cancel_checkout"),
    path("thank-you/", views.thank_you, name="thank_you"),
]
