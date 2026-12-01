import io
import shutil
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from ocr.engine import OCRResult

from .models import ComplianceReport, Scan, ScanImage

User = get_user_model()
TMP_MEDIA = tempfile.mkdtemp()

LABEL = """Sunrise Biscuits
Net Weight: 250 g
MRP Rs. 45.00 (Inclusive of all taxes)
Mfg: 03/2026
Manufactured by: Sunrise Foods Pvt. Ltd., Plot 12, Industrial Estate, Peenya, Bengaluru, Karnataka - 560058
Consumer Care: 1800 123 4567"""


def png_bytes(size=(400, 300), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class ScannerFlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user("alice", "alice@example.com", "pw-Str0ng-pass")
        self.other = User.objects.create_user("bob", "bob@example.com", "pw-Str0ng-pass")
        self.client.login(username="alice", password="pw-Str0ng-pass")

    def test_login_required(self):
        self.client.logout()
        for name in ("scanner:dashboard", "scanner:new", "scanner:history"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302)
            self.assertIn("/accounts/login/", r["Location"])

    def test_register_creates_profile_and_logs_in(self):
        self.client.logout()
        r = self.client.post(reverse("accounts:register"), {
            "username": "carol", "first_name": "Carol", "email": "carol@example.com",
            "password1": "Tr1cky-passw0rd!", "password2": "Tr1cky-passw0rd!"})
        self.assertRedirects(r, reverse("scanner:dashboard"))
        self.assertTrue(User.objects.get(username="carol").profile)

    def test_pages_render(self):
        for name in ("scanner:dashboard", "scanner:new", "scanner:history", "accounts:profile"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("core:landing")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:register")).status_code, 200)

    def test_manual_text_flow_end_to_end(self):
        r = self.client.post(reverse("scanner:new"), {
            "title": "Biscuits", "category": "food", "imported": "auto", "manual_text": LABEL})
        scan = Scan.objects.get()
        self.assertRedirects(r, reverse("scanner:review", args=[scan.pk]))
        self.assertEqual(self.client.get(reverse("scanner:review", args=[scan.pk])).status_code, 200)

        r = self.client.post(reverse("scanner:review", args=[scan.pk]), {
            "title": "Biscuits", "category": "food", "imported": "auto", "generic_name": "Biscuits",
            "edited_text": LABEL, "text_verified": "on", "action": "analyze"})
        self.assertRedirects(r, reverse("scanner:results", args=[scan.pk]))
        scan.refresh_from_db()
        report = scan.latest_report
        self.assertEqual(scan.status, Scan.Status.ANALYZED)
        self.assertEqual(report.results.count(), 10)
        self.assertEqual(report.results.get(code="mrp").status, "pass")
        for url in (reverse("scanner:results", args=[scan.pk]), report.get_absolute_url(), reverse("scanner:history")):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        pdf = self.client.get(reverse("scanner:report_pdf", args=[report.pk]))
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_image_upload_with_mocked_ocr_and_private_serving(self):
        fake = OCRResult(text=LABEL, confidence=88.0, engine="easyocr", words=30)
        with mock.patch("scanner.services.run_ocr", return_value=fake):
            r = self.client.post(reverse("scanner:new"), {
                "title": "Img", "category": "food", "imported": "auto",
                "images": [SimpleUploadedFile("a.png", png_bytes(), "image/png"),
                           SimpleUploadedFile("b.png", png_bytes(), "image/png")]})
        scan = Scan.objects.get()
        self.assertEqual(scan.images.count(), 2)
        self.assertEqual(scan.ocr_confidence, 88.0)
        self.assertIn("Net Weight", scan.edited_text)
        img = scan.images.first()
        self.assertEqual(self.client.get(reverse("scanner:image", args=[img.pk])).status_code, 200)
        # another user cannot see the scan, image or report
        self.client.login(username="bob", password="pw-Str0ng-pass")
        self.assertEqual(self.client.get(reverse("scanner:image", args=[img.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("scanner:review", args=[scan.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("scanner:delete", args=[scan.pk])).status_code, 404)

    def test_low_confidence_missing_is_review_not_fail(self):
        fake = OCRResult(text="Biscuits only", confidence=30.0, engine="easyocr", words=2)
        with mock.patch("scanner.services.run_ocr", return_value=fake):
            self.client.post(reverse("scanner:new"), {
                "title": "Blurry", "category": "food", "imported": "auto",
                "images": [SimpleUploadedFile("a.png", png_bytes(), "image/png")]})
        scan = Scan.objects.get()
        self.client.post(reverse("scanner:review", args=[scan.pk]), {
            "title": "Blurry", "category": "food", "imported": "auto", "edited_text": "Biscuits only", "action": "analyze"})
        report = scan.reports.get()
        self.assertEqual(report.results.get(code="consumer_care").status, "review")
        self.assertEqual(report.fail_count, 0)

    def test_upload_validation(self):
        bad = SimpleUploadedFile("x.png", b"not really an image", "image/png")
        r = self.client.post(reverse("scanner:new"), {"title": "t", "category": "food", "imported": "auto", "images": [bad]})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "not a valid image")
        self.assertEqual(Scan.objects.count(), 0)
        exe = SimpleUploadedFile("evil.exe", png_bytes(), "image/png")
        r = self.client.post(reverse("scanner:new"), {"title": "t", "category": "food", "imported": "auto", "images": [exe]})
        self.assertContains(r, "unsupported file type")
        tiny = SimpleUploadedFile("tiny.png", png_bytes((20, 20)), "image/png")
        r = self.client.post(reverse("scanner:new"), {"title": "t", "category": "food", "imported": "auto", "images": [tiny]})
        self.assertContains(r, "too small")
        r = self.client.post(reverse("scanner:new"), {"title": "t", "category": "food", "imported": "auto"})
        self.assertContains(r, "Upload at least one image")

    def test_history_filters_and_delete(self):
        s1 = Scan.objects.create(user=self.user, title="Alpha rice", edited_text="x")
        s2 = Scan.objects.create(user=self.user, title="Beta soap", status="analyzed", overall="compliant", score=90)
        Scan.objects.create(user=self.other, title="Alpha secret")
        r = self.client.get(reverse("scanner:history"), {"q": "alpha"})
        self.assertContains(r, "Alpha rice")
        self.assertNotContains(r, "Alpha secret")
        self.assertNotContains(r, "Beta soap")
        r = self.client.get(reverse("scanner:history"), {"status": "compliant"})
        self.assertContains(r, "Beta soap")
        self.assertNotContains(r, "Alpha rice")
        self.client.post(reverse("scanner:delete", args=[s1.pk]))
        self.assertFalse(Scan.objects.filter(pk=s1.pk).exists())
        self.assertEqual(self.client.get(reverse("scanner:delete", args=[s2.pk])).status_code, 405)

    def test_preview_endpoint(self):
        scan = Scan.objects.create(user=self.user, title="p", edited_text=LABEL)
        r = self.client.post(reverse("scanner:preview_fields", args=[scan.pk]), data={"text": LABEL, "imported": "auto"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["net_quantity"], "250 g")

    def test_dashboard_stats_with_data(self):
        scan = Scan.objects.create(user=self.user, title="s", edited_text=LABEL, text_verified=True, generic_name="Biscuits")
        from . import services
        services.run_analysis(scan)
        r = self.client.get(reverse("scanner:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "dashboard-data")
