from django.conf import settings
from django.contrib import admin
from django.contrib.auth.views import LoginView
from django.urls import include, path

from app.accessi import LoginForm

urlpatterns = [
    path('login/', LoginView.as_view(authentication_form=LoginForm), name='login'),
    path('', include('django.contrib.auth.urls')),
    path('', include('app.urls')),
]
if settings.ADMIN_PATH:
    urlpatterns.append(path(f'{settings.ADMIN_PATH}/', admin.site.urls))
