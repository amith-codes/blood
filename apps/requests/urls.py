from django.urls import path

from . import views

app_name = "requests"
urlpatterns = [
    path("new/", views.new_request, name="new"),
    path("<int:pk>/verify/", views.verify, name="verify"),
]
