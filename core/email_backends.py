import logging
from base64 import urlsafe_b64encode

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def _raise_for_google_response(response, service):
    try:
        response.raise_for_status()
    except requests.HTTPError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, str) or not error.replace("_", "").isalnum():
            error = "unknown"
        raise requests.HTTPError(
            f"{service} failed with HTTP {response.status_code} (error={error}).",
            response=response,
        ) from None


class GmailAPIEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        messages = [message for message in email_messages if message.recipients()]
        if not messages:
            return 0

        try:
            access_token = self._get_access_token()
        except (requests.RequestException, RuntimeError):
            if not self.fail_silently:
                raise
            log.exception("Gmail API no pudo renovar el token de acceso.")
            return 0
        sent = 0
        for message in messages:
            raw = urlsafe_b64encode(message.message().as_bytes()).decode("ascii").rstrip("=")
            try:
                response = requests.post(
                    SEND_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    json={"raw": raw},
                    timeout=15,
                )
                _raise_for_google_response(response, "Gmail API send")
            except requests.RequestException:
                if not self.fail_silently:
                    raise
                log.exception("Gmail API no pudo enviar un correo.")
                continue
            sent += 1
        return sent

    @staticmethod
    def _get_access_token():
        required = {
            "GOOGLE_CLIENT_ID": settings.GMAIL_API_CLIENT_ID,
            "GOOGLE_CLIENT_SECRET": settings.GMAIL_API_CLIENT_SECRET,
            "GMAIL_API_REFRESH_TOKEN": settings.GMAIL_API_REFRESH_TOKEN,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ImproperlyConfigured(
                "Faltan variables para Gmail API: " + ", ".join(missing)
            )

        response = requests.post(
            TOKEN_URL,
            data={
                "client_id": settings.GMAIL_API_CLIENT_ID,
                "client_secret": settings.GMAIL_API_CLIENT_SECRET,
                "refresh_token": settings.GMAIL_API_REFRESH_TOKEN,
                "grant_type": "refresh_token",
            },
            timeout=15,
        )
        _raise_for_google_response(response, "Google OAuth token refresh")
        token_data = response.json()
        if not isinstance(token_data, dict):
            raise RuntimeError("La respuesta OAuth de Google no es válida.")
        access_token = token_data.get("access_token")
        if not access_token:
            raise RuntimeError("La respuesta OAuth de Google no incluyó access_token.")
        return access_token
