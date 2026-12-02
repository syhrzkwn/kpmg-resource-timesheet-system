"""Root URL configuration.

See https://docs.djangoproject.com/en/5.2/topics/http/urls/
"""

from django.contrib import admin
from django.urls import include, path, re_path

from api.views import ApiNotFoundView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("api.urls")),
    # Any other /api/ path gets the API's JSON 404, not the HTML page. It must come
    # after the API routes above and before the web pages below.
    re_path(r"^api(?:/.*)?$", ApiNotFoundView.as_view()),
    path("", include("accounts.urls")),
    path("", include("timesheets.urls")),
]
