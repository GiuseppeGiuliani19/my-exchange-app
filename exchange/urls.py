from django.contrib import admin
from django.contrib.auth.views import LoginView
from django.urls import include, path

from app.security import LoginForm

urlpatterns = [
    path('admin/', admin.site.urls),
    path('login/', LoginView.as_view(authentication_form=LoginForm), name='login'),
    path('', include('django.contrib.auth.urls')),
    path('', include('app.urls')),
]
