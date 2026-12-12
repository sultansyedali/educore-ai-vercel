from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from core.views import dashboard, manifest_view, service_worker_view, web_login, web_logout
from core.portal_views import portal_page, portal_course, change_password
urlpatterns=[
    path("admin/",admin.site.urls),
    path("login/",web_login,name="login"),
    path("logout/",web_logout,name="logout"),
    path("",dashboard,name="dashboard"),
    path("portal/<slug:portal>/lms/course/<int:course_id>/",portal_course,name="portal-course"),
    path("portal/<slug:portal>/<slug:slug>/",portal_page,name="portal-page"),
    path("change-password/",change_password,name="change-password"),
    path("manifest.json",manifest_view,name="manifest"),
    path("service-worker.js",service_worker_view,name="service-worker"),
    path("api/v1/",include("core.urls")),
    path("api-auth/",include("rest_framework.urls")),
]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
