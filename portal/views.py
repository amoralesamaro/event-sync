from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView

from event.models import Event, Wallet


class PortalIndexView(LoginRequiredMixin, ListView):
    model = Event
    template_name = "portal/index.html"
    context_object_name = "events"

    def get_queryset(self):
        return Event.objects.filter(created_by=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Editing or removing a listing must not change a previous credit.
        wallet = Wallet.objects.filter(user=self.request.user).first()
        context["total_balance"] = wallet.balance if wallet else 0
        return context
