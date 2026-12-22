"""Protezioni comuni: intestazioni del browser, limiti agli invii ripetuti e pagine riservate."""
from datetime import timedelta
from functools import wraps

from django.http import Http404
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .accessi import client_ip
from .models import Attempt

CSP = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; "
       "form-action 'self'; frame-ancestors 'none'")


class SecurityHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Content-Security-Policy', CSP)
        return response


def _key(request, action):
    return salted_hmac('limit', f'{action}:{client_ip(request)}', algorithm='sha256').hexdigest()


def blocked(request, action, limit):
    return Attempt.objects.filter(key=_key(request, action), expires_at__gt=timezone.now()).count() >= limit


def record(request, action, seconds):
    """Nel database e non in memoria: così il limite vale per tutti i processi del sito insieme."""
    now = timezone.now()
    Attempt.objects.filter(expires_at__lte=now).delete()
    Attempt.objects.create(key=_key(request, action), expires_at=now + timedelta(seconds=seconds))


def staff_only(view):
    """Pagine riservate: a chi non è autorizzato non si dice nemmeno che esistono."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404
        return view(request, *args, **kwargs)
    return wrapper
