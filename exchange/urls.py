from django.conf import settings
from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path

from app.accessi import LoginForm
from app.views import ChangePassword

urlpatterns = [
    path('login/', LoginView.as_view(authentication_form=LoginForm), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('password_change/', ChangePassword.as_view(), name='password_change'),
    path('', include('app.urls')),
]
if settings.ADMIN_PATH:
    urlpatterns.append(path(f'{settings.ADMIN_PATH}/', admin.site.urls))
