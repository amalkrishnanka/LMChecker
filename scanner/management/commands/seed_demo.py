"""Create a demo user and a set of analyzed sample scans (text based, no images)."""
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from scanner import services
from scanner.models import Scan

DEMO_USER = "demo"
DEMO_PASSWORD = "Demo@12345"

SAMPLES = [
    ("Sunrise Cream Biscuits 250 g", "food", "Cream Biscuits", "auto", False, """SUNRISE FOODS
Crunchy Cream Biscuits
Net Weight: 250 g
MRP Rs. 45.00 (Inclusive of all taxes)
Mfg: 03/2026
Manufactured and Packed by: Sunrise Foods Pvt. Ltd., Plot 12, Industrial Estate, Peenya, Bengaluru, Karnataka - 560058
Consumer Care: 1800 123 4567, care@sunrisefoods.example
Unit price: Rs. 18 per 100 g"""),
    ("Tasty Spicy Chips", "food", "", "auto", False, """TASTY SNACKS
Spicy Potato Chips
Wt 500 gm
Price 99
Best before 12/2027
Marketed by Snack Co"""),
    ("Sakura Green Tea 100 g", "food", "Green Tea", "auto", False, """Premium Green Tea
Net Qty: 100 g
M.R.P. Rs. 1,299.00 (incl. of all taxes)
Packed on: Jan 2026
Country of Origin: Japan
Imported by: Orient Traders LLP, 14 Ring Road, Andheri, Mumbai, Maharashtra 400001
Customer Care: 022 4000 1234"""),
    ("Glow Face Wash 100 ml", "personal_care", "Face Wash", "auto", False, """GLOW NATURALS
Face Wash
Net Content: 100 ml
MRP Rs. 149 (Inclusive of all taxes)
Mfd: Feb 2026
Manufactured by: Glow Naturals Pvt Ltd, Sector 62, Noida, Uttar Pradesh 201301
For consumer complaints call 1800 200 1234"""),
    ("PureWave Detergent Powder", "household", "Detergent Powder", "auto", False, """PUREWAVE
Detergent Powder
Net Wt. 1 kg
MRP: Rs. 110.00
Pkd: 04/2026
Packed by: PureWave Home Care, Plot 7, Phase 2, GIDC, Vapi, Gujarat 396195"""),
    ("Hearth Mustard Oil 1 L", "food", "Mustard Oil", "auto", False, """HEARTH
Mustard Oil
Net Volume 1 ltr
MRP Rs. 185 incl. of all taxes
Packed on 02/2026
Packed by: Hearth Oils, GT Road, Karnal, Haryana 132001
Customer care: care@hearthoils.example"""),
    ("Zenith Earbuds", "electronics", "Wireless Earbuds", "yes", False, """ZENITH AUDIO
Wireless Earbuds
Qty: 1 N
MRP Rs. 1,999 (Inclusive of all taxes)
Month of import: 05/2026
Country of origin: China
Imported by: Zenith Audio India Pvt Ltd, Okhla Industrial Area, New Delhi 110020
Consumer care: 1800 111 2222, support@zenith.example"""),
    ("Bulk Maida 30 kg", "food", "Maida", "no", True, """GOLDEN MILLS
Maida
Net Weight: 30 kg
Mfg: 05/2026
Manufactured by: Golden Mills, Station Road, Indore, Madhya Pradesh 452001
Consumer Care: 0731 255 0000"""),
    ("Freshly Honey 500 g", "food", "Honey", "auto", False, """FRESHLY
Pure Honey
Net 500 g
MRP Rs. 260.00 (Inclusive of all taxes)
Mfg Date: 01/2026"""),
    ("Kids Notebook A4", "stationery", "Notebook", "auto", False, """BRIGHT STATIONERY
Notebook 172 pages
Qty 1 N
MRP Rs. 60 (incl. of all taxes)
Packed: 03/2026
Manufactured and Marketed by Bright Stationery Co., 21 Mount Road, Chennai, Tamil Nadu 600002
Helpline: 044 2345 6789"""),
]


class Command(BaseCommand):
    help = "Create the demo user and sample analyzed scans."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete the demo user's existing scans first.")

    def handle(self, *args, **opts):
        User = get_user_model()
        user, created = User.objects.get_or_create(
            username=DEMO_USER, defaults={"email": "demo@example.com", "first_name": "Demo User"})
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()
        if opts["reset"]:
            Scan.objects.filter(user=user).delete()
        if Scan.objects.filter(user=user).exists():
            self.stdout.write("Demo scans already exist (use --reset to recreate).")
        else:
            rng = random.Random(7)
            now = timezone.now()
            for i, (title, cat, gname, imported, wholesale, text) in enumerate(SAMPLES):
                scan = Scan.objects.create(
                    user=user, title=title, category=cat, generic_name=gname, imported=imported,
                    wholesale=wholesale, ocr_text=text, edited_text=text, text_verified=True, ocr_confidence=100.0)
                services.run_analysis(scan)
                when = now - timedelta(days=rng.randint(0, 12), hours=rng.randint(0, 20))
                Scan.objects.filter(pk=scan.pk).update(created_at=when)
            self.stdout.write(self.style.SUCCESS(f"Created {len(SAMPLES)} demo scans."))
        self.stdout.write(f"Demo login → username: {DEMO_USER}  password: {DEMO_PASSWORD}")
