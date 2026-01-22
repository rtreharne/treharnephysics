from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('booking/confirm/<uuid:token>/', views.confirm_booking, name='booking_confirm'),
]
