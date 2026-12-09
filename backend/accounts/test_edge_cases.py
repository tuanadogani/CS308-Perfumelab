from django.core.cache import cache
import jwt
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from catalog.factories import make_user


class JwtEdgeCaseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user()

    def setUp(self):
        cache.clear()

    def test_malformed_wrong_signature_and_wrong_token_type_rejected(self):
        forged = jwt.encode(dict(AccessToken.for_user(self.user).payload),
                            "untrusted-test-signing-key-which-is-long-enough", algorithm="HS256")
        tokens = ("not-a-jwt", "a.b.c", forged, str(RefreshToken.for_user(self.user)))
        for token in tokens:
            with self.subTest(token=token):
                self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
                for url in ("/api/auth/me/", "/api/orders/", "/api/wishlist/"):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 401, url)
                    self.assertIn("application/json", response["Content-Type"])
