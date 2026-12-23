from django.db.models import Sum

from cart.models import CartItem


def cart_item_count(request):
    """Show only the current cart, even when the buyer has paid orders."""
    count = 0
    if request.user.is_authenticated:
        items = CartItem.objects.filter(cart__user=request.user, cart__active=True)
        count = items.aggregate(total=Sum("quantity"))["total"] or 0
    return {"cart_item_count": count}
