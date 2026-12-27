from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from core.views import dashboard, manifest_view, service_worker_view, web_login, web_logout, page_not_found
from core.portal_views import portal_page, portal_course, change_password, print_certificate, print_report_card, print_receipt
from core.crud_views import manage_form, manage_delete, manage_undo, manage_action
urlpatterns=[
    path("admin/",admin.site.urls),
    path("login/",web_login,name="login"),
    path("logout/",web_logout,name="logout"),
    path("",dashboard,name="dashboard"),
    path("portal/<slug:portal>/lms/course/<int:course_id>/",portal_course,name="portal-course"),
    path("portal/<slug:portal>/certificates/<int:cert_id>/print/",print_certificate,name="print-certificate"),
    path("portal/<slug:portal>/results/<int:student_id>/report-card/",print_report_card,name="print-report-card"),
    path("portal/<slug:portal>/payments/<int:payment_id>/receipt/",print_receipt,name="print-receipt"),
    path("portal/<slug:portal>/manage/<slug:kind>/add/",manage_form,name="manage-add"),
    path("portal/<slug:portal>/manage/<slug:kind>/<int:obj_id>/edit/",manage_form,name="manage-edit"),
    path("portal/<slug:portal>/manage/<slug:kind>/<int:obj_id>/delete/",manage_delete,name="manage-delete"),
    path("portal/<slug:portal>/manage/<slug:kind>/<int:obj_id>/undo/",manage_undo,name="manage-undo"),
    path("portal/<slug:portal>/manage/<slug:kind>/<int:obj_id>/action/<slug:action>/",manage_action,name="manage-action"),
    path("portal/<slug:portal>/<slug:slug>/",portal_page,name="portal-page"),
    path("change-password/",change_password,name="change-password"),
    path("manifest.json",manifest_view,name="manifest"),
    path("service-worker.js",service_worker_view,name="service-worker"),
    path("api/v1/",include("core.urls")),
    path("api-auth/",include("rest_framework.urls")),
]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()

handler404 = page_not_found
