# Database models for compliance rule configuration.

from django.db import models

from .rules import CONDITIONAL, MANDATORY, RULES_BY_CODE


class RuleSetting(models.Model):
    """Optional per-rule override of the defaults in ``compliance.rules``."""

    CATEGORY_CHOICES = [(MANDATORY, "Mandatory"), (CONDITIONAL, "Conditional")]

    code = models.CharField(
        max_length=50, unique=True,
        choices=[(c, r.title) for c, r in RULES_BY_CODE.items()],
    )
    enabled = models.BooleanField(default=True, help_text="Disabled rules are skipped entirely.")
    category = models.CharField(
        max_length=12, choices=CATEGORY_CHOICES, blank=True,
        help_text="Leave blank to use the default category.",
    )
    weight = models.FloatField(null=True, blank=True, help_text="Score weight. Blank = default.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} ({'on' if self.enabled else 'off'})"
