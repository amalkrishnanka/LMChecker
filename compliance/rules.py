"""Declarative catalogue of the checks performed by the compliance engine.

This module only holds *data*. The logic for each rule lives in
``compliance/engine.py`` (registered by ``code``). Per-installation overrides
(enable/disable, mandatory vs conditional, weight) are stored in the
``RuleSetting`` model and editable in the Django admin.

IMPORTANT: ``reference`` strings point to the Legal Metrology (Packaged
Commodities) Rules, 2011 at rule level only. Sub-clause lettering has been
changed by amendments (e.g. 2017) so it is intentionally not hard-coded here;
always verify against the current Gazette text before relying on a result.
"""
from dataclasses import dataclass

MANDATORY = "mandatory"
CONDITIONAL = "conditional"

RULESET_VERSION = "2011-rules/2017-amend-checklist v1"


@dataclass(frozen=True)
class Rule:
    code: str
    title: str
    summary: str
    category: str          # MANDATORY or CONDITIONAL (default; overridable)
    weight: float
    reference: str
    condition: str = ""    # human description of when a conditional rule applies


RULES = [
    Rule(
        code="manufacturer_packer",
        title="Manufacturer / Packer name & address",
        summary="Name and complete address of the manufacturer and, where different, of the packer.",
        category=MANDATORY, weight=1.5,
        reference="Rule 6(1) – declarations on every package",
    ),
    Rule(
        code="importer",
        title="Importer name & address",
        summary="For imported packages, name and address of the importer.",
        category=CONDITIONAL, weight=1.0,
        reference="Rule 6(1) – declarations on imported packages",
        condition="Applies to imported commodities.",
    ),
    Rule(
        code="generic_name",
        title="Common / generic name of commodity",
        summary="The common or generic name of the commodity contained in the package.",
        category=MANDATORY, weight=1.0,
        reference="Rule 6(1) – declarations on every package",
    ),
    Rule(
        code="net_quantity",
        title="Net quantity declaration",
        summary="Net quantity of the commodity contained in the package, declared as 'Net' quantity.",
        category=MANDATORY, weight=1.5,
        reference="Rules 6(1) & 7 – declaration of net quantity",
    ),
    Rule(
        code="standard_unit",
        title="Standard unit of measure",
        summary="Net quantity expressed in standard (metric) units: g / kg, ml / l, mm / cm / m, or number.",
        category=MANDATORY, weight=1.0,
        reference="Rule 7 – declaration of quantity in standard units",
    ),
    Rule(
        code="mrp",
        title="Maximum Retail Price (inclusive of all taxes)",
        summary="Retail sale price of the package: MRP in rupees, inclusive of all taxes.",
        category=MANDATORY, weight=2.0,
        reference="Rule 6(1) – retail sale price",
        condition="Retail packages. Not claimed for wholesale / industrial packages.",
    ),
    Rule(
        code="date",
        title="Month & year of manufacture / packing / import",
        summary="Month and year in which the commodity was manufactured, packed or imported.",
        category=MANDATORY, weight=1.5,
        reference="Rule 6(1) – date of manufacture, packing or import",
    ),
    Rule(
        code="consumer_care",
        title="Consumer care details",
        summary="Name/address, telephone number or e-mail of the person to contact for consumer complaints.",
        category=MANDATORY, weight=1.0,
        reference="Rule 6(1) – consumer complaints contact",
    ),
    Rule(
        code="country_of_origin",
        title="Country of origin",
        summary="Country of origin of the commodity for imported packages.",
        category=CONDITIONAL, weight=1.0,
        reference="Rule 6(1) – declarations on imported packages",
        condition="Applies to imported commodities.",
    ),
    Rule(
        code="unit_sale_price",
        title="Unit sale price",
        summary="Unit sale price (price per standard unit of measure), where applicable to the commodity and pack size.",
        category=CONDITIONAL, weight=0.5,
        reference="Rule 6 as amended – unit sale price (verify applicability)",
        condition="Depends on the commodity and package; not decidable from the label alone.",
    ),
]

RULES_BY_CODE = {r.code: r for r in RULES}

# Exemption claims the user can make on a scan. Each maps to the rules whose
# declaration is reported as "Not applicable" when the claim is made.
# These are *claims by the user*, surfaced in the report; they are never inferred.
EXEMPTIONS = {
    "wholesale": {
        "label": "Wholesale / industrial / institutional package",
        "not_applicable": ["mrp", "unit_sale_price"],
        "note": "User-claimed wholesale package: retail-price declarations treated as not applicable. "
                "Confirm the package qualifies as a wholesale package under the Rules.",
    },
}
