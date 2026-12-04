# Database models for scans, uploaded images, compliance reports, and check results.

import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse

from accounts.models import Profile


def upload_path(instance, filename):
    ext = Path(filename).suffix.lower() or ".jpg"
    return f"scans/{instance.scan.user_id}/{uuid.uuid4().hex}{ext}"


class Scan(models.Model):
    class Imported(models.TextChoices):
        AUTO = "auto", "Auto-detect"
        YES = "yes", "Yes – imported"
        NO = "no", "No – domestic"

    class Status(models.TextChoices):
        DRAFT = "draft", "Awaiting review"
        ANALYZED = "analyzed", "Analyzed"

    class Overall(models.TextChoices):
        COMPLIANT = "compliant", "Compliant"
        NON_COMPLIANT = "non_compliant", "Non-compliant"
        NEEDS_REVIEW = "needs_review", "Needs review"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="scans")
    title = models.CharField(max_length=140)
    category = models.CharField(max_length=20, choices=Profile.CATEGORY_CHOICES, default="food")
    imported = models.CharField(max_length=4, choices=Imported.choices, default=Imported.AUTO)
    wholesale = models.BooleanField(
        default=False, help_text="Wholesale / industrial package (retail-price declarations treated as not applicable).")
    generic_name = models.CharField(max_length=140, blank=True)

    ocr_text = models.TextField(blank=True, help_text="Raw text produced by OCR (never edited).")
    edited_text = models.TextField(blank=True, help_text="Working text, corrected by the user.")
    text_verified = models.BooleanField(default=False, help_text="User confirmed the text matches the label.")
    ocr_confidence = models.FloatField(default=0.0)
    ocr_engine = models.CharField(max_length=20, blank=True)
    ocr_error = models.CharField(max_length=300, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    overall = models.CharField(max_length=15, choices=Overall.choices, blank=True)
    score = models.FloatField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return self.title

    @property
    def working_text(self):
        return self.edited_text or self.ocr_text

    @property
    def latest_report(self):
        return self.reports.first()

    def get_absolute_url(self):
        if self.status == self.Status.ANALYZED:
            return reverse("scanner:results", args=[self.pk])
        return reverse("scanner:review", args=[self.pk])


class ScanImage(models.Model):
    class Kind(models.TextChoices):
        FRONT = "front", "Front of pack"
        BACK = "back", "Back of pack"
        LABEL = "label", "Label close-up"
        OTHER = "other", "Other"

    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to=upload_path)
    original_name = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.LABEL)
    ocr_text = models.TextField(blank=True)
    ocr_confidence = models.FloatField(default=0.0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.original_name or self.image.name


class ComplianceReport(models.Model):
    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name="reports")
    created_at = models.DateTimeField(auto_now_add=True)
    analyzed_text = models.TextField()
    generic_name = models.CharField(max_length=140, blank=True)
    imported = models.BooleanField(default=False)
    wholesale = models.BooleanField(default=False)
    ocr_confidence = models.FloatField(default=0.0)
    text_verified = models.BooleanField(default=False)
    score = models.FloatField(default=0.0)
    overall = models.CharField(max_length=15, choices=Scan.Overall.choices)
    pass_count = models.PositiveSmallIntegerField(default=0)
    fail_count = models.PositiveSmallIntegerField(default=0)
    review_count = models.PositiveSmallIntegerField(default=0)
    na_count = models.PositiveSmallIntegerField(default=0)
    extracted = models.JSONField(default=dict, blank=True)
    ruleset_version = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Report {self.reference}"

    @property
    def reference(self):
        return f"LMC-{self.created_at:%Y%m%d}-{self.pk:05d}"

    def get_absolute_url(self):
        return reverse("scanner:report", args=[self.pk])


class CheckResult(models.Model):
    class Status(models.TextChoices):
        PASS = "pass", "Pass"
        FAIL = "fail", "Fail"
        REVIEW = "review", "Needs review"
        NA = "na", "Not applicable"

    report = models.ForeignKey(ComplianceReport, on_delete=models.CASCADE, related_name="results")
    order = models.PositiveSmallIntegerField(default=0)
    code = models.CharField(max_length=50)
    title = models.CharField(max_length=140)
    category = models.CharField(max_length=12)
    status = models.CharField(max_length=6, choices=Status.choices)
    found_value = models.CharField(max_length=300, blank=True)
    reason = models.TextField(blank=True)
    suggestion = models.TextField(blank=True)
    reference = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["order"]


@receiver(post_delete, sender=ScanImage)
def delete_image_file(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)
