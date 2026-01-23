from datetime import time, timedelta

from django.core.mail import send_mail
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone

from .forms import BookingRequestForm
from .models import AvailabilityBlock, Booking, WeeklyAvailability

SLOT_MINUTES = 30
WINDOW_DAYS = 30
HOLD_HOURS = 24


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


def build_calendar(start_date):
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
        busy_by_date.setdefault(booking.date, []).append((start, end))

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
                conflicts = False
                for busy_start, busy_end in busy_by_date.get(day, []):
                    if current < busy_end and busy_start < slot_end:
                        conflicts = True
                        break
                if not conflicts:
                    slot_time = time_from_minutes(current)
                    slots.append(
                        {
                            "time": slot_time,
                            "time_str": slot_time.strftime("%H:%M"),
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
                )
                booking.full_clean()
                booking.save()

                confirm_url = request.build_absolute_uri(
                    reverse("booking_confirm", args=[booking.token])
                )
                send_mail(
                    subject="Confirm your booking",
                    message=(
                        "Please confirm your booking by clicking the link below:\n\n"
                        f"{confirm_url}\n\n"
                        "This link expires in 24 hours."
                    ),
                    from_email=None,
                    recipient_list=[booking.email],
                )
                booking_message = (
                    "Thanks! Please check your email to confirm your booking."
                )
        else:
            booking_error = "Please fill in all fields and choose a time slot."

    calendar_days = build_calendar(today)

    context = {
        "calendar_days": calendar_days,
        "form": form,
        "selected_date": selected_date or "",
        "selected_time": selected_time or "",
        "booking_message": booking_message,
        "booking_error": booking_error,
    }
    return render(request, "main/index.html", context)


def confirm_booking(request, token):
    booking = get_object_or_404(Booking, token=token)
    message = ""

    if booking.status == Booking.STATUS_CONFIRMED:
        message = "This booking is already confirmed."
    elif booking.status == Booking.STATUS_CANCELLED:
        message = "This booking has already been cancelled."
    elif booking.is_expired():
        booking.status = Booking.STATUS_CANCELLED
        booking.cancelled_at = timezone.now()
        booking.save(update_fields=["status", "cancelled_at"])
        message = "This confirmation link has expired. Please book again."
    elif not is_range_available(
        booking.date, booking.start_time, booking.duration_minutes, booking.id
    ):
        booking.status = Booking.STATUS_CANCELLED
        booking.cancelled_at = timezone.now()
        booking.save(update_fields=["status", "cancelled_at"])
        message = "That time is no longer available. Please book again."
    else:
        booking.status = Booking.STATUS_CONFIRMED
        booking.confirmed_at = timezone.now()
        booking.save(update_fields=["status", "confirmed_at"])
        message = "Your booking is confirmed."

    return render(
        request,
        "main/booking_status.html",
        {"message": message},
    )
