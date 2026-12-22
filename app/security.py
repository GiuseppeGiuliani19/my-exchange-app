"""Protezioni comuni: intestazioni del browser e limite ai tentativi ripetuti dallo stesso indirizzo."""
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.signals import user_login_failed
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.dispatch import receiver
from django.utils.crypto import salted_hmac

LOGIN_LIMIT, LOGIN_SECONDS = 10, 15 * 60
CSP = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; "
       "form-action 'self'; frame-ancestors 'none'")


class SecurityHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Content-Security-Policy', CSP)
        return response


def client_ip(request):
    if settings.BEHIND_PROXY:
        # L'ultimo valore lo aggiunge il proxy; i precedenti li può inventare il visitatore
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[-1].strip()
        if forwarded:
            return forwarded
    return request.META.get('REMOTE_ADDR', '')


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


class ThrottledLogin:
    """Primo backend: dopo troppi errori ferma ogni accesso, anche da /admin/. Non carica utenti."""

    def authenticate(self, request, **credentials):
        if request is not None and blocked(request, 'login', LOGIN_LIMIT):
            raise PermissionDenied


@receiver(user_login_failed)
def count_failure(sender, request=None, **kwargs):
    if request is not None and not blocked(request, 'login', LOGIN_LIMIT):
        record(request, 'login', LOGIN_SECONDS)


class LoginForm(AuthenticationForm):
    def clean(self):
        if self.request is not None and blocked(self.request, 'login', LOGIN_LIMIT):
            raise ValidationError('Troppi tentativi: riprova tra 15 minuti.')
        return super().clean()
