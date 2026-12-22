from django import template
from django.utils.formats import number_format

register = template.Library()


@register.filter
def amount(value, minimum=0):
    """Decimal without useless zeros: 1.50000 -> 1,5 ; with minimum=2 -> 1,50."""
    if value is None:
        return '—'
    decimals = max(-value.normalize().as_tuple().exponent, minimum)
    return number_format(value, decimals, use_l10n=True, force_grouping=True)
