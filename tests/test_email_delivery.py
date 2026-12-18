import unittest
import io
import urllib.error
from unittest.mock import MagicMock, patch

import email_delivery


class EmailDeliveryTests(unittest.TestCase):
    def test_delivery_fails_closed_without_complete_configuration(self):
        config = email_delivery.DeliveryConfig(enabled=True, api_key="", from_email="desk@example.com")
        with self.assertRaises(email_delivery.DeliveryError):
            email_delivery.send_email(
                recipient="user@example.com", subject="Test", html="<p>Test</p>", config=config
            )

    @patch("email_delivery.urllib.request.urlopen")
    def test_provider_id_is_required_and_returned(self, urlopen):
        response = MagicMock()
        response.read.return_value = b'{"id":"provider-1"}'
        urlopen.return_value.__enter__.return_value = response
        config = email_delivery.DeliveryConfig(enabled=True, api_key="key", from_email="desk@example.com")
        result = email_delivery.send_email(
            recipient="user@example.com", subject="Test", html="<p>Test</p>", config=config
        )
        self.assertEqual(result, "provider-1")
        request = urlopen.call_args.args[0]
        self.assertTrue(request.get_header("User-agent").startswith("TradingDesk/"))
        self.assertEqual(request.get_header("Accept"), "application/json")


if __name__ == "__main__":
    unittest.main()


def test_provider_diagnostics_exclude_private_response_fields():
    bodies = [
        (b'{"cloudflare_error":true,"error_code":1010,"detail":"private@example.com key-secret"}', "client signature blocked"),
        (b'{"name":"validation_error","message":"private@example.com key-secret"}', "validation_error"),
        (b'{"name":"private@example.com key-secret"}', "403"),
    ]
    for body, expected in bodies:
        error = urllib.error.HTTPError("https://api.resend.com/emails", 403, "Forbidden", {}, io.BytesIO(body))
        with patch("email_delivery.urllib.request.urlopen", side_effect=error):
            try:
                email_delivery.send_email(recipient="user@example.com", subject="test", html="test", config=email_delivery.DeliveryConfig(True,"key-secret","desk@example.com"))
                raise AssertionError("Expected provider rejection")
            except email_delivery.DeliveryError as exc:
                assert expected in str(exc)
                assert "private@example.com" not in str(exc)
                assert "key-secret" not in str(exc)
