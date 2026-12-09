from django.urls import path

from . import views

urlpatterns = [
    path("flags", views.client_flags),
]
