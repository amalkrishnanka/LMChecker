"""Business logic that ties OCR, the compliance engine and the database together."""
import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Avg, Count
from django.utils import timezone

from compliance import engine
from ocr import OCRUnavailable, run_ocr

from .models import CheckResult, ComplianceReport, Scan, ScanImage

log = logging.getLogger("scanner")


def run_ocr_for_scan(scan):
    """OCR every image of ``scan`` and (re)build its combined text."""
    texts, confs, engines, errors = [], [], set(), []
    for img in scan.images.all():
        try:
            res = run_ocr(img.image.path)
        except OCRUnavailable as exc:
            errors.append(str(exc))
            break
        except Exception as exc:  # unreadable/corrupt image etc.
            log.exception("OCR failed for image %s", img.pk)
            errors.append(f"{img.original_name or img.pk}: {exc}")
            continue
        img.ocr_text, img.ocr_confidence = res.text, res.confidence
        img.save(update_fields=["ocr_text", "ocr_confidence"])
        engines.add(res.engine)
        if res.text.strip():
            texts.append(res.text.strip())
            confs.append(res.confidence)

    scan.ocr_text = "\n\n".join(texts)
    scan.edited_text = scan.ocr_text
    scan.text_verified = False
    scan.ocr_confidence = round(sum(confs) / len(confs), 1) if confs else 0.0
    scan.ocr_engine = ",".join(sorted(engines))
    scan.ocr_error = "; ".join(errors)[:300]
    if not scan.ocr_error and not texts and scan.images.exists():
        scan.ocr_error = "OCR ran but could not read any text from the image(s)."
    scan.save()
    return scan


@transaction.atomic
def run_analysis(scan):
    """Analyze the scan's working text and persist a new ComplianceReport."""
    text = scan.working_text
    verified = scan.text_verified or (bool(scan.ocr_text) and scan.edited_text.strip() != scan.ocr_text.strip()) \
        or not scan.images.exists()
    res = engine.analyze(
        text, product_name=scan.generic_name, imported=scan.imported, wholesale=scan.wholesale,
        ocr_confidence=scan.ocr_confidence, verified=verified)
    report = ComplianceReport.objects.create(
        scan=scan, analyzed_text=text, generic_name=scan.generic_name, imported=res.imported,
        wholesale=scan.wholesale, ocr_confidence=scan.ocr_confidence, text_verified=verified,
        score=res.score, overall=res.overall,
        pass_count=res.counts[engine.PASS], fail_count=res.counts[engine.FAIL],
        review_count=res.counts[engine.REVIEW], na_count=res.counts[engine.NA],
        extracted=res.extracted, ruleset_version=res.ruleset_version)
    CheckResult.objects.bulk_create([
        CheckResult(report=report, order=i, code=c.code, title=c.title, category=c.category,
                    status=c.status, found_value=c.found_value[:300], reason=c.reason,
                    suggestion=c.suggestion, reference=c.reference)
        for i, c in enumerate(res.checks)])
    scan.status = Scan.Status.ANALYZED
    scan.overall = res.overall
    scan.score = res.score
    scan.save(update_fields=["status", "overall", "score", "updated_at"])
    return report


def dashboard_stats(user):
    scans = Scan.objects.filter(user=user)
    analyzed = scans.filter(status=Scan.Status.ANALYZED)
    total = scans.count()
    n_an = analyzed.count()
    by_overall = {k: analyzed.filter(overall=k).count() for k, _ in Scan.Overall.choices}
    avg = analyzed.aggregate(a=Avg("score"))["a"]

    # last 14 days: scans per day + average score
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    per_day = {d: [] for d in days}
    for s in scans.filter(created_at__date__gte=days[0]).only("created_at", "score"):
        d = timezone.localtime(s.created_at).date()
        if d in per_day:
            per_day[d].append(s.score)
    trend = {
        "labels": [d.strftime("%d %b") for d in days],
        "scans": [len(per_day[d]) for d in days],
        "avg_score": [round(sum(x for x in per_day[d] if x is not None) / max(1, len([x for x in per_day[d] if x is not None])), 1)
                      if any(x is not None for x in per_day[d]) else None for d in days],
    }

    # most frequently failing / flagged rules
    rule_rows = (CheckResult.objects.filter(report__scan__user=user, report__in=_latest_report_ids(user),
                                            status__in=["fail", "review"])
                 .values("code", "title", "status").annotate(n=Count("id")))
    rules = {}
    for row in rule_rows:
        r = rules.setdefault(row["code"], {"title": row["title"], "fail": 0, "review": 0})
        r[row["status"]] = row["n"]
    top_rules = sorted(rules.values(), key=lambda r: r["fail"] * 2 + r["review"], reverse=True)[:6]

    cat_labels = dict(Scan.category.field.choices)
    cats = {}
    for row in scans.values("category").annotate(n=Count("id")):
        cats[cat_labels.get(row["category"], row["category"])] = row["n"]

    return {
        "total": total,
        "analyzed": n_an,
        "pending": total - n_an,
        "avg_score": round(avg, 1) if avg is not None else None,
        "compliance_rate": round(100 * by_overall["compliant"] / n_an) if n_an else None,
        "by_overall": by_overall,
        "chart": {
            "status": {"labels": ["Compliant", "Non-compliant", "Needs review"],
                       "data": [by_overall["compliant"], by_overall["non_compliant"], by_overall["needs_review"]]},
            "trend": trend,
            "rules": {"labels": [r["title"].split(" (")[0] for r in top_rules],
                      "fail": [r["fail"] for r in top_rules], "review": [r["review"] for r in top_rules]},
            "categories": {"labels": list(cats.keys()), "data": list(cats.values())},
        },
    }


def _latest_report_ids(user):
    ids = []
    for s in Scan.objects.filter(user=user, status=Scan.Status.ANALYZED).prefetch_related("reports"):
        r = s.reports.all()[0] if s.reports.all() else None
        if r:
            ids.append(r.pk)
    return ids
