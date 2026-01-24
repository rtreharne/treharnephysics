from django.contrib import admin

from .models import AvailabilityBlock, Booking, EmailSettings, WeeklyAvailability


@admin.register(AvailabilityBlock)
class AvailabilityBlockAdmin(admin.ModelAdmin):
    list_display = ("date", "start_time", "end_time")
    list_filter = ("date",)
    ordering = ("date", "start_time")


@admin.register(WeeklyAvailability)
class WeeklyAvailabilityAdmin(admin.ModelAdmin):
    list_display = ("weekday", "start_time", "end_time", "active")
    list_filter = ("weekday", "active")
    ordering = ("weekday", "start_time")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "email",
        "phone",
        "level",
        "exam_board",
        "date",
        "start_time",
        "duration_minutes",
        "status",
        "payment_status",
    )
    list_filter = ("status", "date")
    search_fields = ("name", "email")
    ordering = ("-created_at",)


@admin.register(EmailSettings)
class EmailSettingsAdmin(admin.ModelAdmin):
    list_display = ("use_brevo", "updated_at")

    def has_add_permission(self, request):
        if EmailSettings.objects.exists():
            return False
        return super().has_add_permission(request)
