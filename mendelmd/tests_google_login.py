from allauth.socialaccount.models import SocialApp
from django.contrib.sites.models import Site
from django.test import TestCase


class GoogleLoginTests(TestCase):
    def test_unconfigured_google_urls_are_404(self):
        for url in ("/accounts/google/login/", "/accounts/google/login/callback/"):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_configured_google_login_is_served(self):
        app = SocialApp.objects.create(provider="google", name="Google", client_id="test-id", secret="test-secret")
        app.sites.add(Site.objects.get_current())
        self.assertEqual(self.client.get("/accounts/google/login/").status_code, 200)
