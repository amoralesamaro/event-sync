from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView
from event.models import Event
import logging


class PortalIndexView(LoginRequiredMixin, ListView):
    model = Event
    template_name = "portal/index.html"
    context_object_name = "events"

    def get_queryset(self):
        # Show only events created by the current user
        return Event.objects.filter(created_by=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        my_events = Event.objects.filter(created_by=user)
        logger = logging.getLogger(__name__)
        logger.debug("Calculating total balance for user: %s", user)

        # Calculate the total revenue by summing up all event revenues
        total_balance = sum(event.calculate_revenue() for event in my_events)

        logger.debug("Total Balance: %s", total_balance)

        context["total_balance"] = total_balance
        return context
