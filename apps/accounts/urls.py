from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("login/", views.login_router, name="login"),
    path("login/donor/", views.DonorLoginView.as_view(), name="login_donor"),
    path("login/hospital/", views.StaffLoginView.as_view(), name="login_staff"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("home/", views.home, name="home"),
]
