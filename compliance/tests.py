from datetime import date

from django.test import SimpleTestCase

from . import engine

GOOD_LABEL = """
SUNRISE FOODS
Crunchy Cream Biscuits
Net Weight: 250 g
MRP ₹ 45.00 (Inclusive of all taxes)
Mfg: 03/2026
Manufactured & Packed by:
Sunrise Foods Pvt. Ltd., Plot 12, Industrial Estate,
Peenya, Bengaluru, Karnataka - 560058
Consumer Care: 1800 123 4567, care@sunrisefoods.example
Unit price: Rs. 18/100 g
"""

IMPORTED_LABEL = """
Premium Green Tea
Net Qty: 100 g
M.R.P. Rs. 1,299.00 (incl. of all taxes)
Packed on: Jan 2026
Country of Origin: Japan
Imported by: Orient Traders LLP, 14 Ring Road, Mumbai, Maharashtra 400001
Marketed by: Orient Traders
Customer Care: 022 4000 1234
"""

BAD_LABEL = """
Tasty Snacks
500 gm
Price 99
Best before 12/2027
Marketed by Snack Co
"""

TODAY = date(2026, 6, 1)


def run(text, **kw):
    return engine.analyze(text, rule_overrides={}, today=TODAY, **kw)


def by_code(result):
    return {c.code: c for c in result.checks}


class EngineTests(SimpleTestCase):
    def test_compliant_label(self):
        r = by_code(run(GOOD_LABEL, product_name="Cream Biscuits"))
        for code in ("manufacturer_packer", "generic_name", "net_quantity", "standard_unit",
                     "mrp", "date", "consumer_care", "unit_sale_price"):
            self.assertEqual(r[code].status, engine.PASS, f"{code}: {r[code].reason}")
        self.assertEqual(r["importer"].status, engine.NA)
        self.assertEqual(r["country_of_origin"].status, engine.NA)

    def test_overall_compliant_when_all_pass(self):
        res = run(GOOD_LABEL, product_name="Cream Biscuits")
        self.assertEqual(res.overall, engine.COMPLIANT)
        self.assertEqual(res.score, 100.0)

    def test_imported_label_auto_detected(self):
        res = run(IMPORTED_LABEL, product_name="Green Tea")
        r = by_code(res)
        self.assertTrue(res.imported)
        self.assertEqual(r["importer"].status, engine.PASS)
        self.assertEqual(r["country_of_origin"].status, engine.PASS)
        self.assertEqual(r["mrp"].status, engine.PASS)
        self.assertEqual(r["mrp"].found_value.startswith("₹1299"), True)
        self.assertEqual(r["date"].status, engine.PASS)
        # imported package without a manufacturer declaration needs a human
        self.assertEqual(r["manufacturer_packer"].status, engine.REVIEW)

    def test_bad_label_failures(self):
        res = run(BAD_LABEL, ocr_confidence=90)
        r = by_code(res)
        self.assertEqual(res.overall, engine.NON_COMPLIANT)
        self.assertEqual(r["manufacturer_packer"].status, engine.REVIEW)  # marketer only
        self.assertEqual(r["net_quantity"].status, engine.REVIEW)         # no 'Net' wording
        self.assertEqual(r["standard_unit"].status, engine.REVIEW)        # 'gm' variant
        self.assertEqual(r["mrp"].status, engine.REVIEW)                  # price w/o MRP wording
        self.assertEqual(r["date"].status, engine.FAIL)                   # only expiry-type date
        self.assertEqual(r["consumer_care"].status, engine.FAIL)

    def test_missing_becomes_review_when_ocr_unreliable(self):
        r = by_code(run("Tasty Snacks", ocr_confidence=30))
        self.assertEqual(r["consumer_care"].status, engine.REVIEW)
        self.assertEqual(r["mrp"].status, engine.REVIEW)
        r = by_code(run("Tasty Snacks", ocr_confidence=30, verified=True))
        self.assertEqual(r["consumer_care"].status, engine.FAIL)

    def test_non_standard_unit_fails(self):
        r = by_code(run("Net Wt: 8 oz"))
        self.assertEqual(r["standard_unit"].status, engine.FAIL)

    def test_dual_unit_prefers_standard(self):
        r = by_code(run("Net Weight 500 g (17.6 oz)"))
        self.assertEqual(r["standard_unit"].status, engine.PASS)

    def test_gross_only_fails(self):
        r = by_code(run("Gross Wt 500 g", verified=True))
        self.assertEqual(r["net_quantity"].status, engine.FAIL)

    def test_future_date_needs_review(self):
        r = by_code(run("Mfg: 12/2030"))
        self.assertEqual(r["date"].status, engine.REVIEW)

    def test_mfg_keyword_not_mistaken_for_party(self):
        r = by_code(run("Mfg: 03/2026\nPacked by: A B Foods, 5 MG Road, Pune 411001", verified=True))
        self.assertEqual(r["manufacturer_packer"].status, engine.PASS)
        self.assertEqual(r["date"].status, engine.PASS)

    def test_wholesale_exemption_marks_retail_rules_na(self):
        r = by_code(run(GOOD_LABEL.replace("MRP", "XXX"), wholesale=True))
        self.assertEqual(r["mrp"].status, engine.NA)
        self.assertEqual(r["unit_sale_price"].status, engine.NA)

    def test_rule_can_be_disabled(self):
        res = engine.analyze(GOOD_LABEL, rule_overrides={"mrp": {"enabled": False}}, today=TODAY)
        self.assertNotIn("mrp", by_code(res))

    def test_domestic_flag_conflict_is_review(self):
        r = by_code(run(IMPORTED_LABEL, imported="no"))
        self.assertEqual(r["importer"].status, engine.REVIEW)

    def test_mrp_tolerates_ocr_punctuation_noise(self):
        r = by_code(run("M.RP. Rs: 1299.00 (incl: of all taxes)"))
        self.assertEqual(r["mrp"].status, engine.PASS)

    def test_mrp_thousands_separator(self):
        r = by_code(run("MRP: Rs. 1,299.00 inclusive of all taxes"))
        self.assertIn("1299", r["mrp"].found_value)
