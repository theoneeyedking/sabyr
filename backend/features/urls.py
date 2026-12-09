from django.urls import path

from . import views

urlpatterns = [
    path("callcenter/status", views.callcenter_status),
    path("scenario", views.scenario_status),
    path("transfers/<uuid:transfer_id>/next-steps", views.next_steps_view),
    path("transfers/<uuid:transfer_id>/scammed", views.scam_report),
    path("scam-reports", views.scam_reports),
    path("statements/<str:token>", views.scam_statement),
    path("transfers/<uuid:transfer_id>/speech", views.voice_links),
    path("speech/<str:token>", views.voice_clip),
    path("safe", views.safe_view),
    path("recipient-guard", views.recipient_guard_view),
    path("recipient-guard/report", views.recipient_guard_report),
]
