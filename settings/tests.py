from django.contrib.sites.models import Site
from django.test import TestCase, override_settings

from allauth.socialaccount.models import SocialApp


@override_settings(ALLOWED_HOSTS=["testserver", "mendelmd.org"])
class LoginPageGoogleButtonTest(TestCase):
    """The Google button used to point at /accounts/google/login/ even with no Google app configured: a 500."""

    def test_no_google_button_without_app(self):
        r = self.client.get("/accounts/login/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'id="google_login"')

    def test_google_button_with_app(self):
        app = SocialApp.objects.create(provider="google", name="Google", client_id="x", secret="y")
        app.sites.add(Site.objects.get_current())
        r = self.client.get("/accounts/login/")
        self.assertContains(r, 'id="google_login"')
        self.assertContains(r, "/accounts/google/login/")


class RobotsTxtTest(TestCase):
    def test_robots_txt(self):
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/plain")
        self.assertIn("Disallow: /", r.content.decode())
        self.assertIn("Allow: /$", r.content.decode())


class SiteMigrationTest(TestCase):
    def test_site_is_mendelmd(self):
        site = Site.objects.get_current()
        self.assertEqual((site.domain, site.name), ("mendelmd.org", "Mendel,MD"))
