"""Pattern-based extraction of label declarations from (OCR) text.

Every extractor is a pure function of the text and returns plain dicts, so the
results can be shown to the user for manual verification and stored as JSON.
Extractors only *find* things; deciding PASS / FAIL / NEEDS REVIEW happens in
``compliance.engine``.
"""
import re
from datetime import date
from pathlib import Path

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_RE = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"

_I = re.I


def normalize_text(text):
    """Tidy OCR output without changing its meaning."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace(" ", " ").replace("–", "-").replace("—", "-")
    text = text.replace("’", "'").replace("‘", "'")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# --------------------------------------------------------------------------
# Manufacturer / packer / importer blocks
# --------------------------------------------------------------------------
_CONNECT = r"(?:\s*(?:&|and|/|,)\s*(?:marketed|packed|packaged|packer|distributed)?)?"
PARTY_PATTERNS = {
    "manufacturer": re.compile(
        r"\b(?:manufactured|manufacturer|mfd\.?|mfg\.?|mfr\.?|made)\b" + _CONNECT +
        r"\s*(?:by|at)\b\s*[:\-]?|\b(?:manufactured|manufacturer|mfd\.?|mfg\.?|mfr\.?)\s*[:\-]", _I),
    "packer": re.compile(
        r"\b(?:packed|packaged|pkd\.?|packer|repacked)\b" + _CONNECT +
        r"\s*(?:by|at)\b\s*[:\-]?|\b(?:packer|pkd\.?)\s*[:\-]", _I),
    "importer": re.compile(
        r"\b(?:imported|importer)\b\s*(?:(?:&|and)\s*(?:marketed|distributed)\s*)?(?:into\s+india\s*)?"
        r"(?:by\b\s*[:\-]?|[:\-])", _I),
    "marketer": re.compile(
        r"\b(?:marketed|distributed|marketer|distributor|sold|sourced)\b\s*(?:(?:&|and)\s*(?:distributed|marketed)\s*)?"
        r"(?:by\b\s*[:\-]?|[:\-])", _I),
}
_ANY_PARTY = re.compile("|".join(p.pattern for p in PARTY_PATTERNS.values()), _I)
_STOP_LINE = re.compile(
    r"^\s*(?:net\b|nett\b|qty\b|quantity\b|mrp\b|m\.r\.p|max(?:imum)?\.?\s*retail|retail\s*price|price\b|batch\b|b\.?\s?no\b|"
    r"mfg\b|mfd\b|pkd\b|packed\s+on|date\s+of|best\s+before|exp\b|expiry|use\s+by|customer\b|consumer\b|toll\b|"
    r"for\s+(?:any\s+)?(?:complaints?|queries)|ingredients?\b|barcode|country\s+of|fssai|lic\b|unit\s+(?:sale\s+)?price)", _I)
_PIN = re.compile(r"(?<![\d])[1-9]\d{2}\s?\d{3}(?![\d])")
_ADDR_WORDS = re.compile(
    r"\b(?:road|rd\.?|street|st\.|lane|nagar|plot|no\.?|sector|industrial|estate|area|phase|district|dist\.?|village|"
    r"floor|building|bldg|near|opp\.?|highway|hwy|colony|park|tower|complex|marg|chowk|taluk|mandal|block|"
    r"andhra|assam|bihar|chhattisgarh|goa|gujarat|haryana|himachal|jharkhand|karnataka|kerala|madhya|maharashtra|"
    r"manipur|meghalaya|odisha|punjab|rajasthan|sikkim|tamil|telangana|tripura|uttar|uttarakhand|bengal|delhi|"
    r"mumbai|chennai|kolkata|bengaluru|bangalore|hyderabad|pune|ahmedabad|noida|gurgaon|gurugram|india|"
    r"china|usa|uk|germany|japan|korea|singapore|malaysia|thailand|uae|vietnam|indonesia)\b", _I)
_DATE_START = re.compile(r"^\s*(?:\d|" + MONTH_RE + r"\b)", _I)


def extract_parties(text):
    """Return list of {role, text, has_name, has_pin, has_address_cue} blocks."""
    lines = text.split("\n")
    blocks = []
    for i, line in enumerate(lines):
        for role, pat in PARTY_PATTERNS.items():
            for m in pat.finditer(line):
                tail = line[m.end():]
                if _DATE_START.match(tail) and role in ("manufacturer", "packer"):
                    continue  # "Mfg: 01/2024" is a date, not a party
                nxt = _ANY_PARTY.search(tail)
                first = tail[:nxt.start()] if nxt else tail
                chunk = [first.strip()]
                if not nxt:
                    for follow in lines[i + 1:i + 5]:
                        if not follow.strip():
                            if any(chunk):
                                break
                            continue
                        if _STOP_LINE.match(follow) or _ANY_PARTY.search(follow[:25]):
                            break
                        chunk.append(follow.strip())
                body = ", ".join(c.strip(" ,") for c in chunk if c.strip(" ,")).strip(" ,:-")
                matched = m.group(0).lower()
                roles = [role]
                if role == "manufacturer" and ("pack" in matched):
                    roles.append("packer")
                for r in roles:
                    blocks.append({
                        "role": r,
                        "text": body,
                        "has_name": bool(re.search(r"[A-Za-z]{3,}", body.split(",")[0] if body else "")),
                        "has_pin": bool(_PIN.search(body)),
                        "has_address_cue": bool(_ADDR_WORDS.search(body)) or body.count(",") >= 2,
                    })
    # de-duplicate identical role/text pairs
    seen, unique = set(), []
    for b in blocks:
        key = (b["role"], b["text"].lower())
        if key not in seen:
            seen.add(key)
            unique.append(b)
    return unique


# --------------------------------------------------------------------------
# Net quantity
# --------------------------------------------------------------------------
# unit token -> (canonical, class, standing)   standing: std | variant | nonstd
_UNITS = {}


def _reg(tokens, canon, klass, standing):
    for t in tokens.split():
        _UNITS[t] = (canon, klass, standing)


_reg("g gram grams", "g", "weight", "std")
_reg("kg kilogram kilograms", "kg", "weight", "std")
_reg("ml millilitre millilitres milliliter milliliters", "ml", "volume", "std")
_reg("l litre litres liter liters", "l", "volume", "std")
_reg("mm millimetre millimetres millimeter millimeters", "mm", "length", "std")
_reg("cm centimetre centimetres centimeter centimeters", "cm", "length", "std")
_reg("m metre metres meter meters", "m", "length", "std")
_reg("n nos no u unit units pcs pc pieces piece count", "N", "number", "std")
_reg("gm gms gr", "g", "weight", "variant")
_reg("kgs kilo", "kg", "weight", "variant")
_reg("ltr ltrs lt", "l", "volume", "variant")
_reg("mls cc", "ml", "volume", "variant")
_reg("mg", "mg", "weight", "variant")
_reg("mtr mtrs", "m", "length", "variant")
_reg("oz ounce ounces lb lbs pound pounds cl dl gallon gallons inch inches ft feet fl", "-", "other", "nonstd")

_UNIT_ALT = "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
_QTY = re.compile(
    r"(?P<mult>\b\d{1,3}\s*[x×*]\s*)?(?<![\d.,])(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>" + _UNIT_ALT + r")\b\.?", _I)
_NET_KW = re.compile(
    r"\b(?P<kw>net\s*(?:quantity|qty|contents?|weight|wt|vol(?:ume)?|measure)|nett?\.?\s*(?:wt|weight|qty|vol)|"
    r"net(?=\s*[:.\-]?\s*\d)|contents?|quantity|qty)\b\.?\s*(?:\(\s*e\s*\)\s*)?[:\-=.]?\s*"
    r"(?P<approx>approx(?:imately)?\.?|about|~)?\s*", _I)
_GROSS_KW = re.compile(r"\bgross\s*(?:wt|weight|qty|quantity)?\b", _I)
_SINGLE_LETTER_UNITS = {"n", "u", "m", "l", "g"}


def _qty_from_match(m, with_keyword, approx=False):
    unit_raw = m.group("unit")
    canon, klass, standing = _UNITS[unit_raw.lower()]
    try:
        num = float(m.group("num").replace(",", "."))
    except ValueError:
        num = 0.0
    return {
        "raw": m.group(0).strip(),
        "value": num,
        "unit_raw": unit_raw,
        "unit": canon,
        "unit_class": klass,
        "standing": standing,
        "multipack": bool(m.group("mult")),
        "has_keyword": with_keyword,
        "approx": approx,
    }


def extract_net_quantity(text):
    keyworded, loose = [], []
    for kw in _NET_KW.finditer(text):
        m = _QTY.match(text, kw.end())
        if m:
            keyworded.append(_qty_from_match(m, True, bool(kw.group("approx"))))
    if not keyworded:
        for m in _QTY.finditer(text):
            unit = m.group("unit").lower()
            before = text[max(0, m.start() - 12):m.start()].lower()
            if re.search(r"(?:per|/|rs\.?|₹|mrp)\s*$", before):
                continue
            if unit in _SINGLE_LETTER_UNITS - {"g", "l"} and not m.group("mult"):
                continue
            loose.append(_qty_from_match(m, False))
    candidates = keyworded or loose
    chosen = None
    for c in candidates:  # prefer a standard-unit declaration if several are present
        if c["standing"] == "std" and c["value"] > 0:
            chosen = c
            break
    if chosen is None and candidates:
        chosen = candidates[0]
    gross_only = bool(_GROSS_KW.search(text)) and not keyworded
    return {
        "found": chosen is not None,
        "chosen": chosen,
        "all": candidates[:6],
        "gross_only": gross_only,
    }


# --------------------------------------------------------------------------
# MRP / price
# --------------------------------------------------------------------------
_CUR = r"(?:rs\.?|₹|inr|rupees)"
_AMOUNT = r"(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,6}(?:[.,]\d{1,2})?)"
_MRP_KW = re.compile(
    r"(?:\bm\.?\s?r\.?\s?p\.?(?![a-z])|\bmax(?:imum|\.)?\s*retail\s*price\b|\bretail\s*(?:sale\s*)?price\b)", _I)
_MRP_AMOUNT = re.compile(
    _MRP_KW.pattern + r"[^\d\n]{0,40}?" + _AMOUNT, _I)


def _to_float(s):
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        s = s.replace(",", "")
    return float(s.replace(",", "."))
_CUR_AMOUNT = re.compile(_CUR + r"\s*[:\-]?\s*" + _AMOUNT, _I)
_SEP = r"[\s.:;,]*"
_INCL_TAX = re.compile(
    r"\bincl[a-z]*" + _SEP + r"(?:of" + _SEP + r")?(?:all" + _SEP + r")?(?:local" + _SEP + r")?tax(?:es)?\b|"
    r"\binc\.?\s*of\s*all\s*tax(?:es)?\b|\ball\s*taxes\s*(?:included|incl)", _I)


def extract_mrp(text):
    keyword = bool(_MRP_KW.search(text.replace("\n", " ")))
    flat = text.replace("\n", " ")
    amounts = []
    for m in _MRP_AMOUNT.finditer(flat):
        amounts.append(m.group(1))
    if not amounts:
        for m in _CUR_AMOUNT.finditer(flat):
            amounts.append(m.group(1))
    if not amounts:
        for m in re.finditer(r"\bprice\b\s*[:\-]?\s*(?:" + _CUR + r")?\s*" + _AMOUNT, flat, _I):
            amounts.append(m.group(1))
    values = []
    for a in amounts:
        try:
            values.append(_to_float(a))
        except ValueError:
            pass
    return {
        "keyword": keyword,
        "amount": values[0] if values else None,
        "amount_text": amounts[0] if amounts else "",
        "distinct_amounts": sorted(set(values)),
        "inclusive_of_taxes": bool(_INCL_TAX.search(flat)),
    }


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------
_DATE_KW = re.compile(
    r"\b(?:mfg|mfd|mfr|manufactur\w*|pkd|pkg|packed|packing|packaged|pack\s*date|date\s+of\s+(?:manufacture|mfg|packing|packaging|import)|"
    r"month\s*(?:&|and)\s*year|imported\s+on|import\s+date|imp\.?\s*date|date\s+of\s+pkg)\b\.?", _I)
_EXPIRY_KW = re.compile(r"\b(?:exp(?:iry)?|best\s*before|use\s*by|expires?)\b", _I)
_DATE_NUM = re.compile(
    r"(?<!\d)(?:(?P<d>[0-3]?\d)[\s/\-.])?(?P<m>0?[1-9]|1[0-2])[\s/\-.](?P<y>(?:20)?\d{2})(?!\d)")
_DATE_TXT = re.compile(
    r"(?<![a-z])(?:(?P<d>[0-3]?\d)[\s/\-.,]*)?(?P<mon>" + MONTH_RE + r")[a-z]*\.?[\s/\-.,']*(?P<y>(?:20)?\d{2})(?!\d)", _I)


def _year(y):
    y = int(y)
    return y + 2000 if y < 100 else y


def _parse_date_near(segment):
    m = _DATE_TXT.search(segment)
    if m:
        return MONTHS[m.group("mon").lower()[:3]], _year(m.group("y")), m.group(0).strip()
    m = _DATE_NUM.search(segment)
    if m:
        return int(m.group("m")), _year(m.group("y")), m.group(0).strip()
    return None


def extract_date(text, today=None):
    today = today or date.today()
    flat = text.replace("\n", " ")
    result = {"keyword": False, "found": False, "text": "", "month": None, "year": None,
              "plausible": None, "only_expiry_dates": False}
    for kw in _DATE_KW.finditer(flat):
        result["keyword"] = True
        window = flat[kw.end(): kw.end() + 45]
        cut = _EXPIRY_KW.search(window)
        if cut:
            window = window[:cut.start()]
        parsed = _parse_date_near(window)
        if parsed:
            month, year, raw = parsed
            result.update(found=True, text=f"{kw.group(0).strip()} {raw}".strip(), month=month, year=year)
            result["plausible"] = (2000 <= year <= today.year) and not (year == today.year and month > today.month + 1)
            return result
    if not result["found"]:
        result["only_expiry_dates"] = bool(_EXPIRY_KW.search(flat)) and bool(_parse_date_near(flat))
    return result


# --------------------------------------------------------------------------
# Consumer care
# --------------------------------------------------------------------------
_CARE_KW = re.compile(
    r"\b(?:customer\s*(?:care|support|service|helpline)|consumer\s*(?:care|complaints?|grievances?|helpline|service)|"
    r"toll[\s-]*free|helpline|grievance|for\s+(?:any\s+)?(?:complaints?|queries|feedback|suggestions)|"
    r"contact\s+us|write\s+to|call\s+us|care\s*line)\b", _I)
_PHONE = re.compile(
    r"(?<![\d])(?:(?:\+?91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}|1800[\s\-]?\d{2,3}[\s\-]?\d{3,4}|"
    r"1860[\s\-]?\d{3}[\s\-]?\d{4}|0\d{2,4}[\s\-]?\d{6,8}|\+?\d{2,3}[\s\-]\d{3,4}[\s\-]\d{4,6})(?![\d])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")


def extract_consumer_care(text):
    phones = [re.sub(r"\s+", " ", m.group(0)).strip() for m in _PHONE.finditer(text)]
    emails = _EMAIL.findall(text)
    kw = _CARE_KW.search(text)
    return {
        "keyword": bool(kw),
        "keyword_text": kw.group(0) if kw else "",
        "phones": phones[:3],
        "emails": emails[:3],
        "has_contact": bool(phones or emails),
    }


# --------------------------------------------------------------------------
# Country of origin
# --------------------------------------------------------------------------
_COUNTRY_PATTERNS = [
    re.compile(r"country\s+of\s+origin\s*[:\-]?\s*([A-Za-z][A-Za-z .]{2,30})", _I),
    re.compile(r"\b(?:made|manufactured|produced|assembled)\s+in\s+([A-Za-z][A-Za-z .]{2,25})", _I),
    re.compile(r"\bproduct\s+of\s+([A-Za-z][A-Za-z .]{2,25})", _I),
]


def extract_country(text):
    for pat in _COUNTRY_PATTERNS:
        m = pat.search(text)
        if m:
            value = re.split(r"[\n,;|]|\s{2,}", m.group(1))[0].strip(" .-")
            value = re.split(r"\b(?:mrp|net|price|mfg|pkd|packed|by|and|for)\b", value, flags=_I)[0].strip(" .-")
            if value:
                return {"found": True, "value": value.title(), "is_india": value.lower() in {"india", "bharat"}}
    return {"found": False, "value": "", "is_india": False}


# --------------------------------------------------------------------------
# Unit sale price
# --------------------------------------------------------------------------
_USP = re.compile(
    r"unit\s*(?:sale\s*)?price|price\s*(?:per|/)\s*(?:kg|g|100\s*g|l|ltr|litre|ml|100\s*ml|10\s*g|piece|pc|unit|m)\b|"
    r"(?:rs\.?|₹)\s*\d+(?:\.\d+)?\s*(?:per|/)\s*(?:kg|100\s*g|10\s*g|g|l|ltr|litre|100\s*ml|ml|piece|pc|unit|m)\b", _I)


def extract_unit_price(text):
    m = _USP.search(text)
    return {"found": bool(m), "text": m.group(0) if m else ""}


# --------------------------------------------------------------------------
# Generic / common name hints
# --------------------------------------------------------------------------
_NAME_KW = re.compile(
    r"\b(?:generic\s+name|common\s+name|name\s+of\s+(?:the\s+)?(?:commodity|product)|commodity|product\s+name|product)\s*[:\-]\s*([^\n]{3,60})", _I)
_LEXICON = None


def _lexicon():
    global _LEXICON
    if _LEXICON is None:
        path = Path(__file__).parent / "data" / "commodities.txt"
        words = [w.strip().lower() for w in path.read_text(encoding="utf-8").splitlines()
                 if w.strip() and not w.startswith("#")]
        _LEXICON = sorted(set(words), key=len, reverse=True)
    return _LEXICON


def extract_generic_name(text):
    m = _NAME_KW.search(text)
    if m:
        return {"source": "label", "value": m.group(1).strip(" .:-")}
    low = text.lower()
    for word in _lexicon():
        if re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", low):
            return {"source": "lexicon", "value": word.title()}
    return {"source": "", "value": ""}


# --------------------------------------------------------------------------
def extract_all(text, today=None):
    text = normalize_text(text)
    parties = extract_parties(text)
    return {
        "parties": parties,
        "net_quantity": extract_net_quantity(text),
        "mrp": extract_mrp(text),
        "date": extract_date(text, today),
        "consumer_care": extract_consumer_care(text),
        "country": extract_country(text),
        "unit_price": extract_unit_price(text),
        "generic_name": extract_generic_name(text),
        "importer_hint": any(p["role"] == "importer" for p in parties),
    }
