import base64
from email.parser import BytesParser
from email.policy import default
from unittest.mock import Mock, patch

import requests
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from .email_backends import GmailAPIEmailBackend


@override_settings(
    GMAIL_API_CLIENT_ID="client-id",
    GMAIL_API_CLIENT_SECRET="client-secret",
    GMAIL_API_REFRESH_TOKEN="refresh-token",
)
class GmailAPIEmailBackendTests(SimpleTestCase):
    @patch("core.email_backends.requests.post")
    def test_sends_html_and_ics_attachment_through_gmail_api(self, post):
        token_response = Mock()
        token_response.json.return_value = {"access_token": "access-token"}
        send_response = Mock()
        post.side_effect = [token_response, send_response]

        message = EmailMultiAlternatives(
            "Confirmación",
            "Texto alternativo",
            "sender@gmail.com",
            ["recipient@example.com"],
        )
        message.attach_alternative("<p>Confirmada</p>", "text/html")
        message.attach("cita.ics", "BEGIN:VCALENDAR", "text/calendar")

        sent = GmailAPIEmailBackend().send_messages([message])

        self.assertEqual(sent, 1)
        self.assertEqual(post.call_count, 2)
        send_call = post.call_args_list[1]
        self.assertEqual(
            send_call.kwargs["headers"]["Authorization"], "Bearer access-token"
        )
        encoded = send_call.kwargs["json"]["raw"]
        encoded += "=" * (-len(encoded) % 4)
        parsed = BytesParser(policy=default).parsebytes(base64.urlsafe_b64decode(encoded))
        self.assertEqual(parsed["Subject"], "Confirmación")
        self.assertTrue(any(part.get_content_type() == "text/html" for part in parsed.walk()))
        self.assertTrue(any(part.get_content_type() == "text/calendar" for part in parsed.walk()))

    @override_settings(GMAIL_API_REFRESH_TOKEN="")
    def test_missing_refresh_token_fails_explicitly(self):
        message = EmailMultiAlternatives(
            "Asunto",
            "Texto",
            "sender@gmail.com",
            ["recipient@example.com"],
        )

        with self.assertRaisesMessage(ImproperlyConfigured, "GMAIL_API_REFRESH_TOKEN"):
            GmailAPIEmailBackend().send_messages([message])

    @patch("core.email_backends.requests.post")
    def test_oauth_error_code_is_reported_without_response_secrets(self, post):
        response = Mock()
        response.status_code = 401
        response.json.return_value = {
            "error": "unauthorized_client",
            "error_description": "sensitive response text",
        }
        response.raise_for_status.side_effect = requests.HTTPError(response=response)
        post.return_value = response

        message = EmailMultiAlternatives(
            "Asunto",
            "Texto",
            "sender@gmail.com",
            ["recipient@example.com"],
        )

        with self.assertRaisesRegex(
            requests.HTTPError,
            r"Google OAuth token refresh failed with HTTP 401 \(error=unauthorized_client\)",
        ) as raised:
            GmailAPIEmailBackend().send_messages([message])

        self.assertNotIn("sensitive response text", str(raised.exception))
