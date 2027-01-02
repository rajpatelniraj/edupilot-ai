import json
import os
import re
from unittest.mock import patch
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .models import Institute, Member


class SeoTests(TestCase):
    def setUp(self):
        self.anon = Client()
        self.org = Institute.objects.create(name="SEO Academy")
        self.owner = User.objects.create_user("seo_owner", password="StrongPassword123!")
        Member.objects.create(org=self.org, user=self.owner, role="Owner")

    def test_landing_json_ld_meta_tags_and_og_dimensions(self):
        with self.settings(SITE_URL="https://edupilot.example", SUPPORT_EMAIL="hi@edupilot.example"):
            res = self.anon.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'rel="canonical" href="https://edupilot.example/"')
        self.assertContains(res, 'property="og:locale" content="en_IN"')
        self.assertContains(res, 'property="og:image:width" content="1344"')
        self.assertContains(res, 'property="og:image:height" content="756"')
        self.assertContains(res, 'name="robots" content="index, follow, max-image-preview:large"')
        self.assertContains(res, 'rel="apple-touch-icon"')

        m = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            res.content.decode("utf-8"),
            re.DOTALL,
        )
        self.assertIsNotNone(m)
        data = json.loads(m.group(1))
        types = {node["@type"] for node in data["@graph"]}
        self.assertTrue({"Organization", "WebSite", "SoftwareApplication", "FAQPage"}.issubset(types))

    def test_legal_and_auth_pages_seo_tags(self):
        with self.settings(SITE_URL="https://edupilot.example"):
            for slug in ("privacy", "terms", "refund-policy", "contact"):
                r = self.anon.get(f"/{slug}/")
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, f'rel="canonical" href="https://edupilot.example/{slug}/"')
                self.assertContains(r, 'name="description"')
            login = self.anon.get("/login/")
            self.assertContains(login, "<title>Sign In · EduPilot AI</title>")
            self.assertContains(login, 'rel="canonical" href="https://edupilot.example/login/"')
            join = self.anon.get("/join/")
            self.assertContains(join, "<title>Create Your Institute · EduPilot AI</title>")

    def test_robots_sitemap_and_noindex_headers(self):
        with self.settings(SITE_URL="https://edupilot.example"):
            rob = self.anon.get("/robots.txt")
            self.assertEqual(rob.status_code, 200)
            body = rob.content.decode()
            for disallow in ("/app/", "/api/", "/auth/", "/export/", "/sessions/", "/admin/"):
                self.assertIn(f"Disallow: {disallow}", body)
            self.assertIn("Sitemap: https://edupilot.example/sitemap.xml", body)

            sm = self.anon.get("/sitemap.xml")
            self.assertEqual(sm.status_code, 200)
            root = ET.fromstring(sm.content)
            ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            locs = {el.text for el in root.findall(".//s:loc", ns)}
            self.assertIn("https://edupilot.example/", locs)
            self.assertIn("https://edupilot.example/privacy/", locs)
            self.assertTrue(root.findall(".//s:lastmod", ns))
            self.assertTrue(root.findall(".//s:priority", ns))

            # Closed signup excludes /join/ from sitemap
            with patch.dict(os.environ, {"ALLOW_SIGNUP": "0"}):
                with self.settings(PROD=True):
                    sm_closed = self.anon.get("/sitemap.xml")
                    self.assertNotIn(b"/join/", sm_closed.content)

        # Private/auth routes emit X-Robots-Tag: noindex, nofollow
        c = Client()
        c.force_login(self.owner)
        self.assertEqual(c.get("/app/Overview/")["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(c.get("/sessions/")["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.anon.get("/login/otp/")["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotIn("X-Robots-Tag", self.anon.get("/"))
