from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('payment/success/<uuid:token>/', views.payment_success, name='payment_success'),
    path('payment/cancel/<uuid:token>/', views.payment_cancel, name='payment_cancel'),
    path('booking/cancel/<uuid:token>/', views.cancel_booking, name='booking_cancel'),
    path('stripe/webhook/', views.stripe_webhook, name='stripe_webhook'),
]
