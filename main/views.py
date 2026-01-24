from datetime import datetime, time, timedelta

import stripe
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from twilio.rest import Client as TwilioClient

from .forms import BookingRequestForm
from .models import AvailabilityBlock, Booking, WeeklyAvailability

SLOT_MINUTES = 30
WINDOW_DAYS = 30
HOLD_HOURS = 24
PRICE_PER_30_GBP = 21


def minutes_from_time(value):
    return value.hour * 60 + value.minute


def time_from_minutes(total_minutes):
    if total_minutes < 0 or total_minutes >= 24 * 60:
        return None
    return time(total_minutes // 60, total_minutes % 60)


def is_range_available(date, start_time, duration_minutes, exclude_booking_id=None):
    end_minutes = minutes_from_time(start_time) + duration_minutes
    end_time = time_from_minutes(end_minutes)
    if end_time is None:
        return False

    has_block = (
        AvailabilityBlock.objects.filter(
            date=date, start_time__lte=start_time, end_time__gte=end_time
        ).exists()
        or WeeklyAvailability.objects.filter(
            weekday=date.weekday(),
            start_time__lte=start_time,
            end_time__gte=end_time,
            active=True,
        ).exists()
    )
    if not has_block:
        return False

    cutoff = timezone.now() - timedelta(hours=HOLD_HOURS)
    bookings = Booking.objects.filter(date=date).filter(
        Q(status=Booking.STATUS_CONFIRMED)
        | Q(status=Booking.STATUS_PENDING, created_at__gte=cutoff)
    )
    if exclude_booking_id:
        bookings = bookings.exclude(id=exclude_booking_id)

    request_start = minutes_from_time(start_time)
    request_end = request_start + duration_minutes
    for booking in bookings:
        booking_start = minutes_from_time(booking.start_time)
        booking_end = booking_start + booking.duration_minutes
        if request_start < booking_end and booking_start < request_end:
            return False
    return True


def build_calendar(start_date, include_details=False, hide_booked=False):
    end_date = start_date + timedelta(days=WINDOW_DAYS - 1)
    blocks = AvailabilityBlock.objects.filter(date__range=(start_date, end_date)).order_by(
        "date", "start_time"
    )
    weekly_blocks = WeeklyAvailability.objects.filter(active=True).order_by(
        "weekday", "start_time"
    )

    cutoff = timezone.now() - timedelta(hours=HOLD_HOURS)
    bookings = Booking.objects.filter(date__range=(start_date, end_date)).filter(
        Q(status=Booking.STATUS_CONFIRMED)
        | Q(status=Booking.STATUS_PENDING, created_at__gte=cutoff)
    )

    busy_by_date = {}
    for booking in bookings:
        start = minutes_from_time(booking.start_time)
        end = start + booking.duration_minutes
        entry = {
            "start": start,
            "end": end,
            "status": booking.status,
        }
        if include_details and booking.status == Booking.STATUS_CONFIRMED:
            entry["details"] = {
                "name": booking.name,
                "email": booking.email,
                "phone": booking.phone or "",
                "level": booking.get_level_display() if booking.level else "",
                "exam_board": (
                    booking.get_exam_board_display() if booking.exam_board else ""
                ),
                "notes": booking.notes or "",
                "date_str": booking.date.strftime("%Y-%m-%d"),
                "time_str": booking.start_time.strftime("%H:%M"),
                "duration": str(booking.duration_minutes),
                "meeting_link": booking.meeting_link or "",
            }
        busy_by_date.setdefault(booking.date, []).append(entry)

    blocks_by_date = {}
    for block in blocks:
        blocks_by_date.setdefault(block.date, []).append(block)

    weekly_by_weekday = {}
    for block in weekly_blocks:
        weekly_by_weekday.setdefault(block.weekday, []).append(block)

    now_local = timezone.localtime()
    now_minutes = minutes_from_time(now_local.time())
    today = now_local.date()

    calendar_days = []
    for offset in range(WINDOW_DAYS):
        day = start_date + timedelta(days=offset)
        slots = []
        slot_minutes_seen = set()
        day_blocks = blocks_by_date.get(day, []) + weekly_by_weekday.get(day.weekday(), [])
        for block in day_blocks:
            block_start = minutes_from_time(block.start_time)
            block_end = minutes_from_time(block.end_time)
            current = block_start
            while current + SLOT_MINUTES <= block_end:
                if day == today and current <= now_minutes:
                    current += SLOT_MINUTES
                    continue
                if current in slot_minutes_seen:
                    current += SLOT_MINUTES
                    continue
                slot_end = current + SLOT_MINUTES
                status = "available"
                slot_details = None
                has_pending = False
                for busy in busy_by_date.get(day, []):
                    if current < busy["end"] and busy["start"] < slot_end:
                        if busy["status"] == Booking.STATUS_CONFIRMED:
                            status = "confirmed"
                            slot_details = busy.get("details")
                            break
                        has_pending = True
                if status != "confirmed" and has_pending:
                    status = "pending"

                slot_time = time_from_minutes(current)
                if not (hide_booked and status != "available"):
                    slots.append(
                        {
                            "time": slot_time,
                            "time_str": slot_time.strftime("%H:%M"),
                            "status": status,
                            "booking": slot_details if include_details else None,
                        }
                    )
                slot_minutes_seen.add(current)
                current += SLOT_MINUTES

        if slots:
            calendar_days.append(
                {
                    "date": day,
                    "date_str": day.strftime("%Y-%m-%d"),
                    "slots": slots,
                }
            )

    return calendar_days


def build_jitsi_link(booking):
    base = settings.JITSI_BASE_URL.rstrip("/")
    return f"{base}/treharnephysics-{booking.token}"


def send_templated_email(subject, recipient, template_base, context):
    text_body = render_to_string(f"main/emails/{template_base}.txt", context)
    html_body = render_to_string(f"main/emails/{template_base}.html", context)
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[recipient],
    )
    message.attach_alternative(html_body, "text/html")
    message.send()


def send_tutor_sms(booking):
    if not (
        settings.TWILIO_ACCOUNT_SID
        and settings.TWILIO_AUTH_TOKEN
        and settings.TWILIO_FROM_NUMBER
        and settings.TUTOR_PHONE_NUMBER
    ):
        return
    client = TwilioClient(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    message = (
        "Booking confirmed: "
        f"{booking.name} {booking.date} {booking.start_time.strftime('%H:%M')} "
        f"({booking.duration_minutes} mins)."
    )
    client.messages.create(
        from_=settings.TWILIO_FROM_NUMBER,
        to=settings.TUTOR_PHONE_NUMBER,
        body=message,
    )


def create_stripe_session(request, booking):
    stripe.api_key = settings.STRIPE_SECRET_KEY
    units = booking.duration_minutes // SLOT_MINUTES
    amount_pence = PRICE_PER_30_GBP * 100
    success_url = request.build_absolute_uri(
        reverse("payment_success", args=[booking.token])
    )
    cancel_url = request.build_absolute_uri(
        reverse("payment_cancel", args=[booking.token])
    )
    expires_at = int((timezone.now() + timedelta(hours=HOLD_HOURS)).timestamp())

    return stripe.checkout.Session.create(
        mode="payment",
        customer_email=booking.email,
        line_items=[
            {
                "price_data": {
                    "currency": "gbp",
                    "unit_amount": amount_pence,
                    "product_data": {
                        "name": "Physics tutoring session",
                        "description": (
                            f"{booking.date} at {booking.start_time.strftime('%H:%M')}"
                        ),
                    },
                },
                "quantity": units,
            }
        ],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={"booking_id": str(booking.id)},
        expires_at=expires_at,
    )


def home(request):
    today = timezone.localdate()

    selected_date = request.GET.get("date") or request.POST.get("date")
    selected_time = request.GET.get("time") or request.POST.get("start_time")

    form = BookingRequestForm(request.POST or None)
    booking_message = None
    booking_error = None

    if request.method == "POST":
        if form.is_valid():
            date = form.cleaned_data["date"]
            start_time = form.cleaned_data["start_time"]
            duration = form.cleaned_data["duration"]

            window_end = today + timedelta(days=WINDOW_DAYS - 1)
            if date < today or date > window_end:
                booking_error = "Please choose a time within the next 30 days."
            elif not is_range_available(date, start_time, duration):
                booking_error = "That time is no longer available. Please choose another slot."
            else:
                level = form.cleaned_data["level"]
                exam_board = (
                    form.cleaned_data["exam_board"]
                    if level == Booking.LEVEL_A_LEVEL
                    else None
                )
                booking = Booking(
                    name=form.cleaned_data["name"],
                    email=form.cleaned_data["email"],
                    phone=form.cleaned_data["phone"],
                    level=level,
                    exam_board=exam_board,
                    notes=form.cleaned_data["notes"],
                    date=date,
                    start_time=start_time,
                    duration_minutes=duration,
                    status=Booking.STATUS_PENDING,
                    payment_status=Booking.PAYMENT_PENDING,
                )
                booking.full_clean()
                booking.save()

                if not settings.STRIPE_SECRET_KEY:
                    booking.status = Booking.STATUS_CANCELLED
                    booking.cancelled_at = timezone.now()
                    booking.save(update_fields=["status", "cancelled_at"])
                    booking_error = "Payment is unavailable right now. Please try again later."
                else:
                    try:
                        session = create_stripe_session(request, booking)
                        booking.stripe_session_id = session.id
                        booking.save(update_fields=["stripe_session_id"])
                        logo_url = request.build_absolute_uri(
                            static("main/logo.png")
                        )
                        total_price = PRICE_PER_30_GBP * (
                            booking.duration_minutes // SLOT_MINUTES
                        )
                        email_context = {
                            "booking_name": booking.name,
                            "booking_date": booking.date.strftime("%Y-%m-%d"),
                            "booking_time": booking.start_time.strftime("%H:%M"),
                            "duration_minutes": booking.duration_minutes,
                            "price_per_30_gbp": PRICE_PER_30_GBP,
                            "total_price_gbp": total_price,
                            "payment_url": session.url,
                            "logo_url": logo_url,
                        }
                        send_templated_email(
                            "Complete your booking payment",
                            booking.email,
                            "payment_request",
                            email_context,
                        )
                        booking_message = (
                            "Thank you for booking - I'm looking forward to working with you.\n\n"
                            "Please check your email (including spam or junk) for the payment "
                            "link. Once payment has been made, you will receive a final "
                            "confirmation and the Jitsi online meeting link in good time "
                            "before the session.\n\n"
                            "If plans change, sessions can be cancelled with a full refund up to "
                            "24 hours beforehand."
                        )
                    except stripe.error.StripeError:
                        booking.status = Booking.STATUS_CANCELLED
                        booking.cancelled_at = timezone.now()
                        booking.save(update_fields=["status", "cancelled_at"])
                        booking_error = (
                            "Payment is unavailable right now. Please try again later."
                        )
        else:
            booking_error = "Please fill in all fields and choose a time slot."

    is_staff = request.user.is_staff
    calendar_days = build_calendar(
        today, include_details=is_staff, hide_booked=not is_staff
    )

    context = {
        "calendar_days": calendar_days,
        "form": form,
        "selected_date": selected_date or "",
        "selected_time": selected_time or "",
        "booking_message": booking_message,
        "booking_error": booking_error,
        "is_staff": is_staff,
    }
    return render(request, "main/index.html", context)

def payment_success(request, token):
    booking = get_object_or_404(Booking, token=token)
    message = "Payment received. You will receive a confirmation email shortly."
    return render(request, "main/booking_status.html", {"message": message})


def payment_cancel(request, token):
    booking = get_object_or_404(Booking, token=token)
    message = "Payment not completed. Your booking is still on hold for 24 hours."
    return render(request, "main/booking_status.html", {"message": message})


def cancel_booking(request, token):
    booking = get_object_or_404(Booking, token=token)
    message = ""

    if booking.status == Booking.STATUS_CANCELLED:
        message = "This booking has already been cancelled."
    else:
        start_dt = datetime.combine(booking.date, booking.start_time)
        start_dt = timezone.make_aware(start_dt, timezone.get_current_timezone())
        if start_dt - timezone.now() < timedelta(hours=24):
            message = (
                "This booking is within 24 hours and cannot be cancelled for a refund."
            )
        else:
            booking.status = Booking.STATUS_CANCELLED
            booking.cancelled_at = timezone.now()
            update_fields = ["status", "cancelled_at"]

            if (
                booking.payment_status == Booking.PAYMENT_PAID
                and booking.stripe_payment_intent_id
                and settings.STRIPE_SECRET_KEY
            ):
                stripe.api_key = settings.STRIPE_SECRET_KEY
                try:
                    stripe.Refund.create(
                        payment_intent=booking.stripe_payment_intent_id
                    )
                    booking.payment_status = Booking.PAYMENT_REFUNDED
                    update_fields.append("payment_status")
                    message = "Your booking has been cancelled and refunded."
                except stripe.error.StripeError:
                    message = (
                        "Your booking was cancelled. A refund will be processed shortly."
                    )
            else:
                message = "Your booking has been cancelled."

            booking.save(update_fields=update_fields)

    return render(request, "main/booking_status.html", {"message": message})


@csrf_exempt
def stripe_webhook(request):
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponseBadRequest("Missing webhook secret.")

    payload = request.body
    sig_header = request.META.get("HTTP_STRIPE_SIGNATURE", "")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        return HttpResponseBadRequest("Invalid payload.")

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        booking_id = session.get("metadata", {}).get("booking_id")
        if booking_id:
            booking = Booking.objects.filter(id=booking_id).first()
            if booking and booking.payment_status != Booking.PAYMENT_PAID:
                booking.status = Booking.STATUS_CONFIRMED
                booking.payment_status = Booking.PAYMENT_PAID
                booking.confirmed_at = timezone.now()
                booking.paid_at = timezone.now()
                booking.stripe_payment_intent_id = session.get("payment_intent")
                booking.stripe_session_id = session.get("id")
                if not booking.meeting_link:
                    booking.meeting_link = build_jitsi_link(booking)
                booking.save(
                    update_fields=[
                        "status",
                        "payment_status",
                        "confirmed_at",
                        "paid_at",
                        "stripe_payment_intent_id",
                        "stripe_session_id",
                        "meeting_link",
                    ]
                )

                cancel_url = request.build_absolute_uri(
                    reverse("booking_cancel", args=[booking.token])
                )
                logo_url = request.build_absolute_uri(static("main/logo.png"))
                total_price = PRICE_PER_30_GBP * (
                    booking.duration_minutes // SLOT_MINUTES
                )
                email_context = {
                    "booking_name": booking.name,
                    "booking_date": booking.date.strftime("%Y-%m-%d"),
                    "booking_time": booking.start_time.strftime("%H:%M"),
                    "duration_minutes": booking.duration_minutes,
                    "price_per_30_gbp": PRICE_PER_30_GBP,
                    "total_price_gbp": total_price,
                    "meeting_link": booking.meeting_link,
                    "cancel_url": cancel_url,
                    "logo_url": logo_url,
                }
                send_templated_email(
                    "Your booking is confirmed",
                    booking.email,
                    "booking_confirmed",
                    email_context,
                )
                send_tutor_sms(booking)

    return HttpResponse(status=200)
