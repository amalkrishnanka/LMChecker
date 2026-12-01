from django.contrib import admin

from .models import CheckResult, ComplianceReport, Scan, ScanImage


class ScanImageInline(admin.TabularInline):
    model = ScanImage
    extra = 0
    readonly_fields = ("ocr_confidence",)


@admin.register(Scan)
class ScanAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "category", "status", "overall", "score", "created_at")
    list_filter = ("status", "overall", "category")
    search_fields = ("title", "user__username")
    inlines = [ScanImageInline]


class CheckResultInline(admin.TabularInline):
    model = CheckResult
    extra = 0


@admin.register(ComplianceReport)
class ComplianceReportAdmin(admin.ModelAdmin):
    list_display = ("id", "scan", "overall", "score", "created_at")
    list_filter = ("overall",)
    inlines = [CheckResultInline]
