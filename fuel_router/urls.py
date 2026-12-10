"""
URL configuration for fuel_router project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, re_path
from routing.views import route_plan, custom_404, custom_500

urlpatterns = [
    path('admin/', admin.site.urls),
    path("api/route/", route_plan, name="route-plan"),
    path("api/route", route_plan, name="route-plan-no-slash"),
    re_path(r"^.*$", custom_404),
]
handler404 = custom_404
handler500 = custom_500
