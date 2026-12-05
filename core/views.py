from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse


def healthz(request):
    """Lightweight health endpoint for Render; intentionally avoids the database."""
    return HttpResponse("ok", content_type="text/plain")


def frontend(request):
    """Serve React's compiled entry point if WhiteNoise does not intercept it."""
    index_path = settings.WHITENOISE_ROOT / "index.html"
    if not index_path.is_file():
        raise Http404("The React frontend has not been built.")
    return FileResponse(index_path.open("rb"), content_type="text/html")
