from django.urls import path

from . import views

app_name = "scanner"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("scan/new/", views.new_scan, name="new"),
    path("scan/<int:pk>/review/", views.review, name="review"),
    path("scan/<int:pk>/rerun-ocr/", views.rerun_ocr, name="rerun_ocr"),
    path("scan/<int:pk>/preview/", views.preview_fields, name="preview_fields"),
    path("scan/<int:pk>/results/", views.results, name="results"),
    path("scan/<int:pk>/delete/", views.delete_scan, name="delete"),
    path("history/", views.history, name="history"),
    path("reports/<int:pk>/", views.report_detail, name="report"),
    path("reports/<int:pk>/pdf/", views.report_pdf, name="report_pdf"),
    path("media/scan-image/<int:pk>/", views.scan_image, name="image"),
]
