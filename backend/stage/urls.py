from django.urls import path

from . import views

urlpatterns = [
    path("demo/session", views.my_session),
    path("demo/signals", views.device_signals),
    path("demo/proof/<str:transfer_hash>", views.proof),
    path("demo/<str:code>/join", views.join),
    path("stage/current", views.current),
    path("stage/health", views.health),
    path("stage/health/llm", views.health_llm),
    path("stage/heartbeat", views.heartbeat),
    path("stage/flags", views.flags),
    path("stage/<str:code>", views.state),
    path("stage/<str:code>/settings", views.stage_settings),
    path("stage/<str:code>/bank", views.bank),
    path("stage/<str:code>/dossier/<uuid:transfer_id>", views.dossier),
    path("stage/<str:code>/call", views.call),
    path("stage/<str:code>/callcenter", views.callcenter),
    path("stage/<str:code>/scenario", views.scenario),
    path("stage/<str:code>/shadow", views.shadow),
    path("stage/<str:code>/shadow-run", views.shadow_run),
    path("stage/<str:code>/label", views.analyst_label),
    path("stage/<str:code>/trusted", views.trusted),
    path("stage/<str:code>/trusted-login", views.trusted_login),
    path("stage/<str:code>/recipient-login", views.recipient_login),
    path("stage/<str:code>/pin", views.pin),
    path("stage/<str:code>/second-act", views.second_act),
    path("stage/<str:code>/reset", views.reset),
]
