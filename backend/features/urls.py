from django.urls import path

from . import views

urlpatterns = [
    path("callcenter/status", views.callcenter_status),
    path("scenario", views.scenario_status),
    path("transfers/<uuid:transfer_id>/next-steps", views.next_steps_view),
]
