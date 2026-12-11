from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from core.views import dashboard, manifest_view, service_worker_view, web_login, web_logout
urlpatterns=[path("admin/",admin.site.urls),path("login/",web_login,name="login"),path("logout/",web_logout,name="logout"),path("",dashboard,name="dashboard"),path("manifest.json",manifest_view,name="manifest"),path("service-worker.js",service_worker_view,name="service-worker"),path("api/v1/",include("core.urls")),path("api-auth/",include("rest_framework.urls"))]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
