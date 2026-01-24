from django.apps import apps
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.console import EmailBackend as ConsoleBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend
from django.db.utils import OperationalError, ProgrammingError


class RoutingEmailBackend(BaseEmailBackend):
    def _use_brevo(self):
        try:
            model = apps.get_model("main", "EmailSettings")
            settings_row = model.objects.first()
            return bool(settings_row and settings_row.use_brevo)
        except (OperationalError, ProgrammingError):
            return False

    def _brevo_configured(self):
        return bool(settings.BREVO_SMTP_USER and settings.BREVO_SMTP_PASSWORD)

    def _select_backend(self):
        if self._use_brevo() and self._brevo_configured():
            return SmtpBackend(
                host=settings.BREVO_SMTP_HOST,
                port=settings.BREVO_SMTP_PORT,
                username=settings.BREVO_SMTP_USER,
                password=settings.BREVO_SMTP_PASSWORD,
                use_tls=settings.BREVO_SMTP_USE_TLS,
                fail_silently=self.fail_silently,
            )
        return ConsoleBackend(fail_silently=self.fail_silently)

    def send_messages(self, email_messages):
        backend = self._select_backend()
        return backend.send_messages(email_messages)
