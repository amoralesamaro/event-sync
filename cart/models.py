from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth.models import User
from django.db import models


class Cart(models.Model):
    PAYMENT_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("failed", "Failed"),
    ]
    TAX_RATE = Decimal("0.07")

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="carts")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    payment_status = models.CharField(
        max_length=20, choices=PAYMENT_STATUS_CHOICES, default="pending"
    )
    payment_intent_id = models.CharField(max_length=255, unique=True, null=True, editable=False)
    amount_cents = models.PositiveIntegerField(null=True, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=models.Q(active=True),
                                    name="one_open_cart_per_user"),
        ]

    @staticmethod
    def tax(subtotal):
        return (subtotal * Cart.TAX_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def total_cost(self):
        return sum((item.total_price for item in self.items.select_related("event")), Decimal("0"))

    @property
    def tax_amount(self):
        return self.tax(self.total_cost)

    @property
    def total_with_tax(self):
        subtotal = self.total_cost
        return subtotal + self.tax(subtotal)


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, related_name="items", on_delete=models.CASCADE)
    event = models.ForeignKey("event.Event", on_delete=models.SET_NULL, null=True)
    quantity = models.PositiveIntegerField(default=1)
    # Keep the agreed price and recipient even if the listing later changes.
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, editable=False)
    organizer = models.ForeignKey(User, on_delete=models.PROTECT, null=True, editable=False)

    @property
    def price(self):
        if self.unit_price is not None:
            return self.unit_price
        return self.event.price if self.event_id else Decimal("0")

    @property
    def total_price(self):
        return self.price * self.quantity

    def __str__(self):
        return f"{self.quantity}x {self.event or 'Removed event'} in {self.cart}"
