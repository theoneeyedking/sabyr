from django.urls import path

from . import views

urlpatterns = [
    path("demo/session", views.my_session),
    path("demo/<str:code>/join", views.join),
    path("stage/current", views.current),
    path("stage/<str:code>", views.state),
    path("stage/<str:code>/settings", views.stage_settings),
    path("stage/<str:code>/call", views.call),
    path("stage/<str:code>/trusted", views.trusted),
    path("stage/<str:code>/trusted-login", views.trusted_login),
    path("stage/<str:code>/pin", views.pin),
    path("stage/<str:code>/reset", views.reset),
]
