# Database models for application user profiles and account preferences.

from django.conf import settings
from django.db import models


class Profile(models.Model):
    """Stores user-specific organization and profile data in the database."""

    CATEGORY_CHOICES = [
        ("food", "Food & Beverages"),
        ("personal_care", "Personal Care & Cosmetics"),
        ("household", "Household Products"),
        ("electronics", "Electronics & Appliances"),
        ("apparel", "Textiles & Apparel"),
        ("stationery", "Stationery & Toys"),
        ("other", "Other"),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    organization = models.CharField(max_length=120, blank=True)
    designation = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    default_category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="food")

    def __str__(self):
        return f"Profile of {self.user}"
