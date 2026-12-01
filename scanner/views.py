import json
import logging
import mimetypes

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from compliance import engine
from ocr import available_engines

from . import services
from .forms import HistoryFilterForm, ScanReviewForm, ScanUploadForm
from .models import ComplianceReport, Scan, ScanImage
from .pdf import build_report_pdf

log = logging.getLogger("scanner")

DETECT_ROWS = [
    ("manufacturer_packer", "Manufacturer / packer"), ("importer", "Importer"), ("generic_name", "Generic name (guess)"),
    ("net_quantity", "Net quantity"), ("mrp", "MRP"), ("date", "Mfg / pack / import date"),
    ("consumer_care", "Consumer care"), ("country", "Country of origin"), ("unit_price", "Unit sale price"),
    ("imported_detected", "Imported product?"),
]


def _own_scan(request, pk):
    return get_object_or_404(Scan.objects.prefetch_related("images"), pk=pk, user=request.user)


@login_required
def dashboard(request):
    stats = services.dashboard_stats(request.user)
    recent = Scan.objects.filter(user=request.user).prefetch_related("images")[:6]
    return render(request, "scanner/dashboard.html", {
        "nav": "dashboard", "stats": stats, "recent": recent, "chart_data": stats["chart"],
        "ocr_engines": available_engines(),
    })


@login_required
@require_http_methods(["GET", "POST"])
def new_scan(request):
    prof = getattr(request.user, "profile", None)
    initial = {"category": prof.default_category if prof else "food"}
    form = ScanUploadForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST":
        # Django's FileField only receives one file; hand it the whole list.
        form = ScanUploadForm(request.POST, request.FILES, initial=initial)
        if form.is_valid():
            d = form.cleaned_data
            files = d["images"]
            manual = (d["manual_text"] or "").strip()
            scan = Scan.objects.create(
                user=request.user, title=(d["title"] or "").strip() or "Untitled scan",
                category=d["category"], imported=d["imported"], wholesale=d["wholesale"])
            for f in files:
                ScanImage.objects.create(scan=scan, image=f, original_name=f.name[:200])
            if files:
                services.run_ocr_for_scan(scan)
            if manual:
                scan.ocr_text = scan.ocr_text or manual
                scan.edited_text = manual if not files else (scan.edited_text + "\n\n" + manual).strip()
                scan.text_verified = not files
                scan.ocr_confidence = scan.ocr_confidence if files else 100.0
                scan.save()
            if scan.ocr_error and not scan.working_text:
                messages.warning(request, f"OCR problem: {scan.ocr_error} You can type the label text manually below.")
            elif scan.ocr_error:
                messages.warning(request, f"Some images could not be processed: {scan.ocr_error}")
            else:
                messages.success(request, "Image(s) scanned. Please review the extracted text before analysis.")
            return redirect("scanner:review", pk=scan.pk)
    return render(request, "scanner/new_scan.html", {
        "nav": "scan", "form": form, "ocr_engines": available_engines(),
        "MAX_IMAGES": settings.MAX_IMAGES_PER_SCAN, "MAX_MB": settings.MAX_UPLOAD_MB,
    })


@login_required
@require_http_methods(["GET", "POST"])
def review(request, pk):
    scan = _own_scan(request, pk)
    form = ScanReviewForm(request.POST or None, instance=scan)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        edited = obj.edited_text.strip() != (scan.ocr_text or "").strip()
        obj.text_verified = obj.text_verified or (edited and bool(scan.ocr_text))
        obj.save()
        if request.POST.get("action") == "analyze":
            if not obj.working_text.strip():
                messages.error(request, "There is no text to analyze. Enter or correct the label text first.")
            else:
                report = services.run_analysis(obj)
                messages.success(request, "Compliance analysis complete.")
                return redirect("scanner:results", pk=obj.pk)
        else:
            messages.success(request, "Draft saved.")
            return redirect("scanner:review", pk=scan.pk)
    suggestion = engine.preview(scan.working_text, scan.imported) if scan.working_text else {}
    return render(request, "scanner/review.html", {
        "nav": "scan", "scan": scan, "form": form, "images": scan.images.all(), "suggestion": suggestion,
        "detect_rows": DETECT_ROWS,
        "ocr_engines": available_engines(),
    })


@login_required
@require_POST
def rerun_ocr(request, pk):
    scan = _own_scan(request, pk)
    if not scan.images.exists():
        messages.error(request, "This scan has no images to run OCR on.")
    else:
        services.run_ocr_for_scan(scan)
        if scan.ocr_error:
            messages.warning(request, f"OCR problem: {scan.ocr_error}")
        else:
            messages.success(request, "OCR re-run. Your earlier manual edits were replaced by the new OCR text.")
    return redirect("scanner:review", pk=scan.pk)


@login_required
@require_POST
def preview_fields(request, pk):
    """Live extraction summary for the review page (JSON)."""
    scan = _own_scan(request, pk)
    try:
        payload = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "bad json"}, status=400)
    text = str(payload.get("text", ""))[:20000]
    imported = payload.get("imported") if payload.get("imported") in ("auto", "yes", "no") else scan.imported
    return JsonResponse(engine.preview(text, imported))


@login_required
def results(request, pk):
    scan = _own_scan(request, pk)
    report = scan.latest_report
    if scan.status != Scan.Status.ANALYZED or report is None:
        messages.info(request, "Review the text and run the analysis first.")
        return redirect("scanner:review", pk=scan.pk)
    return render(request, "scanner/results.html", {
        "nav": "history", "scan": scan, "report": report, "results": report.results.all(),
        "images": scan.images.all(),
    })


@login_required
def report_detail(request, pk):
    report = get_object_or_404(ComplianceReport.objects.select_related("scan"), pk=pk, scan__user=request.user)
    return render(request, "scanner/report.html", {
        "nav": "history", "report": report, "scan": report.scan, "results": report.results.all(),
        "other_reports": report.scan.reports.exclude(pk=report.pk)[:10],
        "images": report.scan.images.all(),
    })


@login_required
def report_pdf(request, pk):
    report = get_object_or_404(ComplianceReport.objects.select_related("scan", "scan__user"), pk=pk, scan__user=request.user)
    pdf = build_report_pdf(report)
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{report.reference}.pdf"'
    return resp


@login_required
def history(request):
    form = HistoryFilterForm(request.GET or None)
    qs = Scan.objects.filter(user=request.user).prefetch_related("images")
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            qs = qs.filter(Q(title__icontains=d["q"]) | Q(generic_name__icontains=d["q"]) | Q(edited_text__icontains=d["q"]))
        if d["status"] == "draft":
            qs = qs.filter(status=Scan.Status.DRAFT)
        elif d["status"]:
            qs = qs.filter(overall=d["status"])
        if d["category"]:
            qs = qs.filter(category=d["category"])
        if d["date_from"]:
            qs = qs.filter(created_at__date__gte=d["date_from"])
        if d["date_to"]:
            qs = qs.filter(created_at__date__lte=d["date_to"])
        if d["sort"]:
            qs = qs.order_by(d["sort"], "-created_at")
    page = Paginator(qs, 10).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "scanner/history.html", {
        "nav": "history", "form": form, "page": page, "querystring": params.urlencode(), "total": page.paginator.count,
    })


@login_required
@require_POST
def delete_scan(request, pk):
    scan = get_object_or_404(Scan, pk=pk, user=request.user)
    title = scan.title
    scan.delete()
    messages.success(request, f"Deleted “{title}”.")
    return redirect("scanner:history")


@login_required
def scan_image(request, pk):
    """Serve a private upload only to its owner."""
    img = get_object_or_404(ScanImage.objects.select_related("scan"), pk=pk, scan__user=request.user)
    try:
        fh = img.image.open("rb")
    except FileNotFoundError:
        raise Http404
    ctype = mimetypes.guess_type(img.image.name)[0] or "application/octet-stream"
    resp = FileResponse(fh, content_type=ctype)
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, max-age=3600"
    return resp

