"""Generate synthetic product-label images to try the scanner with."""
from pathlib import Path

from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]
BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
]

LABELS = {
    "compliant_label.png": {
        "band": (79, 70, 229),
        "title": "SUNRISE FOODS",
        "lines": [
            ("b", "Crunchy Cream Biscuits"),
            ("", ""),
            ("", "Net Weight: 250 g"),
            ("b", "MRP Rs. 45.00 (Inclusive of all taxes)"),
            ("", "Unit price: Rs. 18 per 100 g"),
            ("", "Mfg: 03/2026"),
            ("", ""),
            ("", "Manufactured and Packed by:"),
            ("", "Sunrise Foods Pvt. Ltd., Plot 12, Industrial Estate,"),
            ("", "Peenya, Bengaluru, Karnataka - 560058"),
            ("", ""),
            ("", "Consumer Care: 1800 123 4567"),
            ("", "Email: care@sunrisefoods.example"),
        ],
    },
    "noncompliant_label.png": {
        "band": (190, 70, 70),
        "title": "TASTY SNACKS",
        "lines": [
            ("b", "Spicy Potato Chips"),
            ("", ""),
            ("", "Wt 500 gm"),
            ("", "Price 99"),
            ("", "Best before 12/2027"),
            ("", ""),
            ("", "Marketed by Snack Co"),
        ],
    },
    "imported_label.png": {
        "band": (14, 116, 144),
        "title": "SAKURA TEA CO.",
        "lines": [
            ("b", "Premium Green Tea"),
            ("", ""),
            ("", "Net Qty: 100 g"),
            ("b", "M.R.P. Rs. 1299.00 (incl. of all taxes)"),
            ("", "Packed on: Jan 2026"),
            ("", "Country of Origin: Japan"),
            ("", ""),
            ("", "Imported by: Orient Traders LLP,"),
            ("", "14 Ring Road, Andheri, Mumbai, Maharashtra 400001"),
            ("", ""),
            ("", "Customer Care: 022 4000 1234"),
        ],
    },
}


def _font(candidates, size):
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default(size=size)


class Command(BaseCommand):
    help = "Create sample label images in ./sample_labels for testing the scanner."

    def add_arguments(self, parser):
        parser.add_argument("--out", default="sample_labels")

    def handle(self, *args, **opts):
        out = Path(opts["out"])
        out.mkdir(exist_ok=True)
        regular, bold = _font(FONT_CANDIDATES, 44), _font(BOLD_CANDIDATES, 48)
        for name, spec in LABELS.items():
            img = Image.new("RGB", (1400, 1300), (252, 252, 250))
            d = ImageDraw.Draw(img)
            d.rectangle([0, 0, 1400, 190], fill=spec["band"])
            d.text((60, 55), spec["title"], font=_font(BOLD_CANDIDATES, 78), fill=(255, 255, 255))
            y = 260
            for style, line in spec["lines"]:
                if line:
                    d.text((60, y), line, font=bold if style == "b" else regular, fill=(25, 25, 35))
                y += 74
            img.save(out / name)
            self.stdout.write(f"Created {out / name}")
