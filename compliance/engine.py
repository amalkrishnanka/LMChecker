"""Compliance engine: turns extracted label declarations into a checklist.

Statuses
    PASS    declaration found and consistent with the checklist
    FAIL    required declaration missing/incorrect (text judged reliable)
    REVIEW  uncertain: needs a human (OCR doubt, ambiguous or unverifiable)
    NA      not applicable (conditional rule not triggered / exemption claimed)

A *missing* declaration is only a FAIL when the text can be trusted - i.e. the
user verified it, or mean OCR confidence is above ``OCR_RELIABLE_CONFIDENCE``.
Otherwise it is NEEDS REVIEW, since the declaration may exist but be unread.
"""
from dataclasses import asdict, dataclass, field
from typing import Callable

from django.conf import settings

from . import extractors
from .rules import EXEMPTIONS, RULES, RULESET_VERSION

PASS, FAIL, REVIEW, NA = "pass", "fail", "review", "na"
COMPLIANT, NON_COMPLIANT, NEEDS_REVIEW = "compliant", "non_compliant", "needs_review"
STATUS_CREDIT = {PASS: 1.0, REVIEW: 0.5, FAIL: 0.0}


@dataclass
class Context:
    product_name: str = ""
    imported_flag: str = "auto"      # auto | yes | no
    wholesale: bool = False
    confidence: float = 100.0
    verified: bool = False
    imported: bool = False           # resolved below

    @property
    def reliable(self):
        threshold = getattr(settings, "OCR_RELIABLE_CONFIDENCE", 65)
        return self.verified or self.confidence >= threshold


@dataclass
class CheckOutcome:
    code: str
    title: str
    category: str
    status: str
    found_value: str = ""
    reason: str = ""
    suggestion: str = ""
    reference: str = ""
    weight: float = 1.0


@dataclass
class AnalysisResult:
    checks: list
    score: float
    overall: str
    counts: dict
    extracted: dict
    imported: bool
    ruleset_version: str = RULESET_VERSION

    def as_dict(self):
        return asdict(self)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _clip(s, n=140):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _missing(ctx, what, suggestion):
    if ctx.reliable:
        return FAIL, f"{what} was not found on the label text.", suggestion
    return (REVIEW,
            f"{what} was not detected, but OCR confidence is low so it may simply not have been read.",
            f"Check the label image and correct the text if present. {suggestion}")


def _resolve_imported(ex, ctx):
    if ctx.imported_flag == "yes":
        return True
    if ctx.imported_flag == "no":
        return False
    country = ex["country"]
    return bool(ex["importer_hint"] or (country["found"] and not country["is_india"]))


def _party_status(blocks, ctx, what, suggestion):
    """Shared evaluation for manufacturer/packer and importer blocks."""
    if not blocks:
        s, r, g = _missing(ctx, what, suggestion)
        return s, "", r, g
    best = sorted(blocks, key=lambda b: (b["has_pin"], b["has_address_cue"], b["has_name"], len(b["text"])), reverse=True)[0]
    value = _clip(f"{best['role'].title()}: {best['text']}")
    if best["has_name"] and best["has_pin"]:
        return PASS, value, "Name and address with PIN code detected.", ""
    if best["has_name"] and best["has_address_cue"]:
        return (REVIEW, value, "Name and some address text detected, but no PIN code was found.",
                "Declare the complete postal address including the PIN code.")
    if not ctx.reliable:
        return (REVIEW, value, "A name was detected but no complete address; OCR confidence is low.",
                "Verify the address on the label and correct the text.")
    return FAIL, value, "A name was detected but no postal address could be identified.", suggestion


# --------------------------------------------------------------------------
# Checkers  (code -> function(ex, ctx) -> (status, value, reason, suggestion))
# --------------------------------------------------------------------------
CHECKERS: dict[str, Callable] = {}


def checker(code):
    def deco(fn):
        CHECKERS[code] = fn
        return fn
    return deco


@checker("manufacturer_packer")
def check_manufacturer(ex, ctx):
    blocks = [b for b in ex["parties"] if b["role"] in ("manufacturer", "packer")]
    sugg = "Print 'Manufactured by' / 'Packed by' followed by the name and full address (with PIN code)."
    if not blocks:
        importer = [b for b in ex["parties"] if b["role"] == "importer"]
        marketer = [b for b in ex["parties"] if b["role"] == "marketer"]
        if marketer or (ctx.imported and importer):
            who = "Marketer" if marketer else "Importer"
            return (REVIEW, _clip(f"{who}: {(marketer or importer)[0]['text']}"),
                    f"Only a {who.lower()} declaration was found; this does not by itself identify the manufacturer or packer.",
                    "Confirm the manufacturer/packer is also declared with name and address.")
    status, value, reason, sugg = _party_status(blocks, ctx, "Manufacturer / packer name and address", sugg)
    if status == PASS and len({b["role"] for b in blocks}) == 1:
        reason += " If the manufacturer is not the packer, the packer must also be declared."
    return status, value, reason, sugg


@checker("importer")
def check_importer(ex, ctx):
    blocks = [b for b in ex["parties"] if b["role"] == "importer"]
    if not ctx.imported:
        if blocks and ctx.imported_flag == "no":
            return (REVIEW, _clip(blocks[0]["text"]),
                    "Marked as domestic, but the label contains an 'Imported by' declaration.",
                    "Set 'Imported product' to Yes if the commodity is imported.")
        return NA, "", "Not an imported commodity, so an importer declaration is not required.", ""
    s, v, r, g = _party_status(blocks, ctx, "Importer name and address",
                               "Add 'Imported by' followed by the importer's name and full Indian address.")
    return s, v, r, g


@checker("generic_name")
def check_generic_name(ex, ctx):
    text_low = ex["_text_low"]
    gn = ex["generic_name"]
    if ctx.product_name:
        words = [w for w in ctx.product_name.lower().replace("-", " ").split() if len(w) > 2]
        if words and all(w in text_low for w in words):
            return PASS, ctx.product_name, "Generic/common name confirmed by reviewer and present in label text.", ""
        return (REVIEW, ctx.product_name,
                "Reviewer entered a name that could not be matched in the label text.",
                "Make sure the common/generic name is printed on the package.")
    if gn["source"] == "label":
        return PASS, gn["value"], "Name declared under an explicit 'name/commodity' heading.", ""
    if gn["source"] == "lexicon":
        return (REVIEW, gn["value"], f"'{gn['value']}' looks like the commodity name but this is a keyword guess.",
                "Confirm the common/generic name in the review step so it can be validated.")
    return (REVIEW, "", "The generic name cannot be identified automatically from the text.",
            "Enter the common/generic name on the review page and confirm it is printed on the label.")


@checker("net_quantity")
def check_net_quantity(ex, ctx):
    nq = ex["net_quantity"]
    c = nq["chosen"]
    if not c or (nq["gross_only"] and not c["has_keyword"]):
        if nq["gross_only"]:
            return (FAIL, "", "Only a gross weight/quantity appears to be declared; net quantity is required.",
                    "Declare 'Net Weight' / 'Net Quantity' with a value and standard unit.")
        s, r, g = _missing(ctx, "Net quantity", "Print e.g. 'Net Weight: 500 g' or 'Net Volume: 1 l'.")
        return s, "", r, g
    value = c["raw"]
    if c["value"] <= 0:
        return FAIL, value, "The declared net quantity is zero or not a valid number.", "Declare the correct quantity."
    if not c["has_keyword"]:
        return (REVIEW, value, "A quantity was found but not under a 'Net' quantity/weight/volume declaration.",
                "Prefix the quantity with 'Net Weight', 'Net Quantity' or 'Net Volume'.")
    if c["approx"]:
        return (REVIEW, value, "The quantity is qualified as approximate.",
                "Declare the exact net quantity instead of 'approx'.")
    if c["multipack"]:
        return (REVIEW, value, "A multi-unit pack was detected (e.g. '6 x 50 g').",
                "Also state the total net quantity of the package.")
    return PASS, value, "Net quantity declared with a 'Net' heading.", ""


@checker("standard_unit")
def check_standard_unit(ex, ctx):
    c = ex["net_quantity"]["chosen"]
    if not c:
        return REVIEW, "", "No quantity was found, so the unit could not be evaluated.", "Declare the net quantity first."
    unit = c["unit_raw"]
    if c["standing"] == "std":
        return PASS, unit, f"'{unit}' is a standard unit ({c['unit_class']}).", ""
    if c["standing"] == "variant":
        return (REVIEW, unit, f"'{unit}' is a non-standard abbreviation/variant of '{c['unit']}'.",
                f"Use the standard symbol '{c['unit']}'.")
    return (FAIL, unit, f"'{unit}' is not a standard metric unit of weight, volume or length.",
            "Declare the quantity in g/kg, ml/l, mm/cm/m or number.")


@checker("mrp")
def check_mrp(ex, ctx):
    m = ex["mrp"]
    sugg = "Print 'MRP ₹ <amount> (Inclusive of all taxes)'."
    if m["amount"] is None:
        what = "MRP amount" if m["keyword"] else "Maximum Retail Price"
        s, r, g = _missing(ctx, what, sugg)
        return s, "", r, g
    value = f"₹{m['amount']:g}" + (" (incl. of all taxes)" if m["inclusive_of_taxes"] else "")
    if m["amount"] <= 0:
        return FAIL, value, "The declared price is zero or invalid.", "Declare the correct MRP."
    if not m["keyword"]:
        return (REVIEW, value, "A price was found but without 'MRP' / 'Maximum Retail Price' wording.",
                "Label the price as 'MRP' or 'Maximum Retail Price'.")
    if not m["inclusive_of_taxes"]:
        return (REVIEW, value, "MRP found, but the words 'inclusive of all taxes' were not detected.",
                "Add '(Inclusive of all taxes)' next to the MRP.")
    return PASS, value, "MRP declared in rupees, stated as inclusive of all taxes.", ""


@checker("date")
def check_date(ex, ctx):
    d = ex["date"]
    sugg = "Print e.g. 'Mfg: 03/2025', 'Packed on: Mar 2025' or 'Imported on: 03/2025'."
    if d["found"]:
        if d["plausible"]:
            return PASS, d["text"], "Month and year of manufacture/packing/import declared.", ""
        return (REVIEW, d["text"], "The date found looks implausible (in the future or too old).",
                "Check the month and year for OCR or printing errors.")
    if d["keyword"]:
        s, r, g = _missing(ctx, "A readable month/year after the manufacture/packing heading", sugg)
        return s, "", r, g
    if d["only_expiry_dates"]:
        s, r, g = _missing(ctx, "A manufacture/packing/import date (only expiry-type dates appear)", sugg)
        return s, "", r, g
    s, r, g = _missing(ctx, "Month and year of manufacture/packing/import", sugg)
    return s, "", r, g


@checker("consumer_care")
def check_consumer_care(ex, ctx):
    c = ex["consumer_care"]
    contact = ", ".join(c["phones"] + c["emails"])
    if c["has_contact"] and c["keyword"]:
        return PASS, _clip(contact), "Consumer care wording with a telephone number and/or e-mail detected.", ""
    if c["has_contact"]:
        return (REVIEW, _clip(contact), "A phone number or e-mail exists but is not labelled as consumer care/complaints contact.",
                "Add a heading such as 'Consumer Care' with name/address, phone and e-mail.")
    if c["keyword"]:
        s, r, g = _missing(ctx, "A telephone number or e-mail for consumer complaints", "Add phone number and/or e-mail.")
        return s, c["keyword_text"], r, g
    s, r, g = _missing(ctx, "Consumer care details", "Add 'For consumer complaints contact:' with name, address, phone and e-mail.")
    return s, "", r, g


@checker("country_of_origin")
def check_country(ex, ctx):
    c = ex["country"]
    if ctx.imported:
        if c["found"]:
            return PASS, c["value"], "Country of origin declared.", ""
        s, r, g = _missing(ctx, "Country of origin", "Add 'Country of Origin: <country>' (or 'Made in …').")
        return s, "", r, g
    if c["found"] and not c["is_india"] and ctx.imported_flag == "no":
        return (REVIEW, c["value"], "Marked as domestic, but the label gives a foreign country of origin.",
                "Set 'Imported product' to Yes if applicable.")
    note = f" (label states: {c['value']})" if c["found"] else ""
    return NA, c["value"], "Not an imported commodity, so a country-of-origin declaration is not required." + note, ""


@checker("unit_sale_price")
def check_unit_price(ex, ctx):
    u = ex["unit_price"]
    if u["found"]:
        return PASS, _clip(u["text"]), "A unit sale price declaration was detected.", ""
    return (REVIEW, "",
            "No unit sale price found. Whether it is required depends on the commodity and pack size, which cannot be determined from the label alone.",
            "Confirm applicability under the current Rules; if applicable, print the price per standard unit (e.g. per kg / per l).")


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def effective_rules(overrides=None):
    """Merge default rules with DB overrides. ``overrides``: {code: dict} for tests."""
    if overrides is None:
        from .models import RuleSetting
        overrides = {
            s.code: {"enabled": s.enabled, "category": s.category, "weight": s.weight}
            for s in RuleSetting.objects.all()
        }
    rules = []
    for r in RULES:
        o = overrides.get(r.code, {})
        if not o.get("enabled", True):
            continue
        rules.append((r, o.get("category") or r.category, o.get("weight") or r.weight))
    return rules


def analyze(text, *, product_name="", imported="auto", wholesale=False,
            ocr_confidence=100.0, verified=False, rule_overrides=None, today=None):
    ex = extractors.extract_all(text, today)
    ex["_text_low"] = extractors.normalize_text(text).lower()
    ctx = Context(product_name=(product_name or "").strip(), imported_flag=imported or "auto",
                  wholesale=bool(wholesale), confidence=float(ocr_confidence or 0), verified=bool(verified))
    ctx.imported = _resolve_imported(ex, ctx)

    na_by_exemption = {}
    if ctx.wholesale:
        for code in EXEMPTIONS["wholesale"]["not_applicable"]:
            na_by_exemption[code] = EXEMPTIONS["wholesale"]["note"]

    checks = []
    for rule, category, weight in effective_rules(rule_overrides):
        if rule.code in na_by_exemption:
            status, value, reason, sugg = NA, "", na_by_exemption[rule.code], ""
        else:
            status, value, reason, sugg = CHECKERS[rule.code](ex, ctx)
        checks.append(CheckOutcome(
            code=rule.code, title=rule.title, category=category, status=status, found_value=value,
            reason=reason, suggestion=sugg, reference=rule.reference, weight=weight))

    counts = {PASS: 0, FAIL: 0, REVIEW: 0, NA: 0}
    earned = total = 0.0
    for c in checks:
        counts[c.status] += 1
        if c.status != NA:
            total += c.weight
            earned += c.weight * STATUS_CREDIT[c.status]
    score = round(100 * earned / total, 1) if total else 0.0
    if counts[FAIL]:
        overall = NON_COMPLIANT
    elif counts[REVIEW] or not counts[PASS]:
        overall = NEEDS_REVIEW
    else:
        overall = COMPLIANT

    ex.pop("_text_low", None)
    return AnalysisResult(checks=checks, score=score, overall=overall, counts=counts,
                          extracted=ex, imported=ctx.imported)


def preview(text, imported="auto"):
    """Light-weight extraction summary for the live review panel."""
    ex = extractors.extract_all(text)
    nq = ex["net_quantity"]["chosen"]
    parties = ex["parties"]
    care = ex["consumer_care"]
    mrp = ex["mrp"]
    return {
        "manufacturer_packer": next((_clip(b["text"], 90) for b in parties if b["role"] in ("manufacturer", "packer")), ""),
        "importer": next((_clip(b["text"], 90) for b in parties if b["role"] == "importer"), ""),
        "generic_name": ex["generic_name"]["value"],
        "generic_name_source": ex["generic_name"]["source"],
        "net_quantity": nq["raw"] if nq else "",
        "mrp": (f"₹{mrp['amount']:g}" + (" incl. taxes" if mrp["inclusive_of_taxes"] else "")) if mrp["amount"] is not None else "",
        "date": ex["date"]["text"] if ex["date"]["found"] else "",
        "consumer_care": ", ".join(care["phones"] + care["emails"]),
        "country": ex["country"]["value"],
        "unit_price": ex["unit_price"]["text"],
        "imported_detected": _resolve_imported(ex, Context(imported_flag=imported)),
    }
