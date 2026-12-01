from django import forms
from django.conf import settings

from accounts.models import Profile
from core.forms import BootstrapFormMixin

from .models import Scan
from .validators import validate_label_image


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            return [single(d, initial) for d in data]
        return [single(data, initial)] if data else []


class ScanUploadForm(BootstrapFormMixin, forms.Form):
    title = forms.CharField(max_length=140, required=False, label="Product name / scan title",
                            widget=forms.TextInput(attrs={"placeholder": "e.g. Sunrise Cream Biscuits 250 g"}))
    category = forms.ChoiceField(choices=Profile.CATEGORY_CHOICES, label="Product category")
    imported = forms.ChoiceField(choices=Scan.Imported.choices, initial=Scan.Imported.AUTO,
                                 label="Imported product?")
    wholesale = forms.BooleanField(required=False, label="Wholesale / industrial package")
    images = MultipleFileField(required=False, widget=MultipleFileInput(attrs={"accept": "image/*", "hidden": True}))
    manual_text = forms.CharField(
        required=False, label="…or type / paste the label text",
        widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Use this if you have no image or OCR is unavailable."}))

    def clean_images(self):
        files = self.cleaned_data.get("images") or []
        if len(files) > settings.MAX_IMAGES_PER_SCAN:
            raise forms.ValidationError(f"Upload at most {settings.MAX_IMAGES_PER_SCAN} images per scan.")
        for f in files:
            validate_label_image(f)
        return files

    def clean(self):
        data = super().clean()
        if not data.get("images") and not (data.get("manual_text") or "").strip() and "images" not in self.errors:
            raise forms.ValidationError("Upload at least one image of the product label, or paste the label text.")
        return data


class ScanReviewForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Scan
        fields = ("title", "category", "imported", "wholesale", "generic_name", "edited_text", "text_verified")
        widgets = {
            "edited_text": forms.Textarea(attrs={"rows": 18, "spellcheck": "false", "class": "font-mono"}),
            "generic_name": forms.TextInput(attrs={"placeholder": "e.g. Cream Biscuits"}),
        }
        labels = {
            "edited_text": "Label text",
            "generic_name": "Common / generic name of the commodity",
            "imported": "Imported product?",
            "wholesale": "Wholesale / industrial package",
            "text_verified": "I have checked this text against the physical label",
        }

    def clean_edited_text(self):
        text = (self.cleaned_data.get("edited_text") or "").strip()
        if len(text) > 20000:
            raise forms.ValidationError("Text is too long (limit 20,000 characters).")
        return text


class HistoryFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[
        ("", "All results"), ("compliant", "Compliant"), ("non_compliant", "Non-compliant"),
        ("needs_review", "Needs review"), ("draft", "Awaiting review")])
    category = forms.ChoiceField(required=False, choices=[("", "All categories")] + Profile.CATEGORY_CHOICES)
    sort = forms.ChoiceField(required=False, choices=[
        ("-created_at", "Newest first"), ("created_at", "Oldest first"),
        ("-score", "Score: high to low"), ("score", "Score: low to high")])
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
