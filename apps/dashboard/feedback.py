import json
import logging
from base64 import b64decode

from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponseBadRequest, JsonResponse
from django.urls import path
from django.views.decorators.http import require_POST
from tellme.forms import FeedbackForm
from tellme.views import get_notification_function

from apps.management.views import ScreenshotView


@require_POST
@login_required
def post_feedback(request):
    # django-tellme 0.7.3 still calls Django's removed request.is_ajax().
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return HttpResponseBadRequest()
    try:
        feedback = json.loads(request.POST["feedback"])
        data = {
            "user": request.user.pk,
            "url": feedback["url"],
            "comment": feedback["note"],
            "browser": json.dumps(feedback["browser"]),
        }
        files = {}
        image = feedback.get("img", "")
        if image != "":
            if not isinstance(image, str) or not image.startswith(
                "data:image/png;base64,"
            ):
                return HttpResponseBadRequest()
            screenshot = b64decode(image.split(",", 1)[1], validate=True)
            files["screenshot"] = SimpleUploadedFile("screenshot.png", screenshot)
    except (KeyError, ValueError, TypeError, RecursionError):
        return HttpResponseBadRequest()

    form = FeedbackForm(data, files)
    if not form.is_valid():
        return JsonResponse({"error": form.errors}, status=400)
    item = form.save()
    if hasattr(settings, "TELLME_FEEDBACK_EMAIL"):
        try:
            get_notification_function()(request, item)
        except Exception:
            logging.getLogger(__name__).warning(
                "Could not send notification for saved feedback %s", item.pk
            )
    return JsonResponse({})


app_name = "tellme"
urlpatterns = [
    path("post_feedback/", post_feedback, name="post_feedback"),
    path(
        "get_feedback_screenshot/<int:pk>/",
        permission_required("tournament.app_management")(
            ScreenshotView.as_view(pk_url_kwarg="pk")
        ),
        name="get_feedback_screenshot",
    ),
]
