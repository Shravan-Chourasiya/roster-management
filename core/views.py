from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render

from .forms import TestRecordForm
from .models import TestRecord


def healthz(request):
    """Lightweight health endpoint for Render; intentionally avoids the database."""
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    """Show the submission form and the stored records.

    POST submissions are validated, saved, and redirected back to the page
    (Post/Redirect/Get) so a refresh does not resubmit the form.
    """
    if request.method == "POST":
        form = TestRecordForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Your record was saved to Supabase.")
            return redirect("core:home")
    else:
        form = TestRecordForm()

    # Meta.ordering already returns the newest records first.
    records = TestRecord.objects.all()

    return render(request, "home.html", {"form": form, "records": records})
