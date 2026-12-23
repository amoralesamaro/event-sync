from decimal import Decimal

from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.db import models


class Wallet(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    balance = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))

    def __str__(self):
        return f"{self.user.username}'s Wallet"


class Event(models.Model):
    category = models.ForeignKey(
        "Category", related_name="events", on_delete=models.CASCADE
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    image = models.ImageField(upload_to="events_images", blank=True, null=True)
    location = models.CharField(max_length=255)
    event_date = models.DateField()
    event_time = models.TimeField(blank=True, null=True)
    is_sold = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User, related_name="events", on_delete=models.CASCADE
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def calculate_revenue(self):
        """
        Calculate the total revenue for this event from all paid cart items.
        """
        from cart.models import CartItem  # Import dynamically to avoid circular import

        paid = CartItem.objects.filter(event=self, cart__payment_status="confirmed")
        return sum((line.total_price for line in paid.select_related("event")), Decimal("0"))

    def __str__(self):
        return self.name


class Category(models.Model):
    name = models.CharField(max_length=255)

    class Meta:
        ordering = ("name",)
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name
