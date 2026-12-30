from django.urls import path

from .views import help, info, tos

app_name = "about"

urlpatterns = [
    path("info", info, name="info"),
    path("tos", tos, name="tos"),
    path("", help, name="help"),
    path("<slug:page>.md", help, name="help"),
]
