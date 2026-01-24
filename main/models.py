import uuid
from datetime import datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class WeeklyAvailability(models.Model):
    WEEKDAY_CHOICES = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["weekday", "start_time"]

    def clean(self):
        if self.end_time <= self.start_time:
            raise ValidationError("End time must be after start time.")

    def __str__(self):
        weekday_label = dict(self.WEEKDAY_CHOICES).get(self.weekday, "Unknown")
        return f"{weekday_label} {self.start_time}-{self.end_time}"


class AvailabilityBlock(models.Model):
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["date", "start_time"]

    def clean(self):
        if self.end_time <= self.start_time:
            raise ValidationError("End time must be after start time.")

    def __str__(self):
        return f"{self.date} {self.start_time}-{self.end_time}"


class Booking(models.Model):
    STATUS_PENDING = "pending"
    STATUS_CONFIRMED = "confirmed"
    STATUS_CANCELLED = "cancelled"

    PAYMENT_PENDING = "pending"
    PAYMENT_PAID = "paid"
    PAYMENT_REFUNDED = "refunded"
    PAYMENT_FAILED = "failed"

    LEVEL_GCSE = "gcse"
    LEVEL_A_LEVEL = "a-level"

    LEVEL_CHOICES = [
        (LEVEL_GCSE, "GCSE"),
        (LEVEL_A_LEVEL, "A-Level"),
    ]

    EXAM_BOARD_CHOICES = [
        ("aqa", "AQA"),
        ("pearson-edexcel", "Pearson Edexcel"),
        ("ocr", "OCR"),
        ("wjec", "WJEC"),
        ("eduqas", "Eduqas"),
        ("ccea", "CCEA"),
        ("other", "Other / Don't know"),
    ]

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_CONFIRMED, "Confirmed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    PAYMENT_STATUS_CHOICES = [
        (PAYMENT_PENDING, "Pending"),
        (PAYMENT_PAID, "Paid"),
        (PAYMENT_REFUNDED, "Refunded"),
        (PAYMENT_FAILED, "Failed"),
    ]

    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True, null=True)
    level = models.CharField(
        max_length=10, choices=LEVEL_CHOICES, blank=True, null=True
    )
    exam_board = models.CharField(
        max_length=20, choices=EXAM_BOARD_CHOICES, blank=True, null=True
    )
    notes = models.TextField(blank=True, null=True)
    date = models.DateField()
    start_time = models.TimeField()
    duration_minutes = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    payment_status = models.CharField(
        max_length=10, choices=PAYMENT_STATUS_CHOICES, default=PAYMENT_PENDING
    )
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    stripe_session_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_payment_intent_id = models.CharField(max_length=255, blank=True, null=True)
    meeting_link = models.URLField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["date", "start_time"]),
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self):
        return f"{self.name} {self.date} {self.start_time}"

    def clean(self):
        if self.duration_minutes % 30 != 0:
            raise ValidationError("Duration must be in 30-minute increments.")
        if not self.level:
            raise ValidationError("Level is required.")

    def end_time(self):
        start_dt = datetime.combine(self.date, self.start_time)
        return (start_dt + timedelta(minutes=self.duration_minutes)).time()

    def is_expired(self):
        if self.status != self.STATUS_PENDING:
            return False
        return timezone.now() > self.created_at + timedelta(hours=24)


class EmailSettings(models.Model):
    use_brevo = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Email settings"
        verbose_name_plural = "Email settings"

    def __str__(self):
        return "Email settings"
