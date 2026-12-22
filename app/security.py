"""Protezioni comuni: intestazioni del browser, limiti agli invii ripetuti e pagine riservate."""
from functools import wraps

from django.core.cache import cache
from django.http import Http404
from django.utils.crypto import salted_hmac

from .accessi import client_ip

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
    return 'limit:' + salted_hmac('limit', f'{action}:{client_ip(request)}', algorithm='sha256').hexdigest()


def blocked(request, action, limit):
    return cache.get(_key(request, action), 0) >= limit


def record(request, action, seconds):
    key = _key(request, action)
    cache.add(key, 0, seconds)
    try:
        cache.incr(key)
    except ValueError:  # scaduto proprio adesso
        cache.set(key, 1, seconds)


def staff_only(view):
    """Pagine riservate: a chi non è autorizzato non si dice nemmeno che esistono."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404
        return view(request, *args, **kwargs)
    return wrapper
