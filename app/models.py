from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

CRYPTOS = (('btc', 'BTC'), ('eth', 'ETH'), ('dot', 'DOT'), ('ada', 'ADA'))


def money_field(**kwargs):
    kwargs.setdefault('default', Decimal('0'))
    return models.DecimalField(
        max_digits=20, decimal_places=5,
        validators=[MinValueValidator(Decimal('0'))], **kwargs)


class Wallet(models.Model):
    profile = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    datetime = models.DateTimeField(auto_now_add=True)
    fiat_budget = money_field()
    btc_budget = money_field()
    eth_budget = money_field()
    dot_budget = money_field()
    ada_budget = money_field()

    def __str__(self):
        return f'Wallet di {self.profile}'


class Order(models.Model):
    BUY, SELL = 'buy', 'sell'
    OPEN, EXECUTED, CANCELLED = 'open', 'executed', 'cancelled'

    profile = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='orders')
    datetime = models.DateTimeField(auto_now_add=True)
    # Limit price in euro for one unit.
    price = money_field()
    quantity = money_field()
    filled = money_field(editable=False)
    choice = models.CharField(max_length=4, choices=((BUY, 'Compra'), (SELL, 'Vendi')))
    crypto = models.CharField(max_length=3, choices=CRYPTOS)
    # Private order: only this user can match it.
    reserved_for = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name='reserved_orders')
    status = models.CharField(
        max_length=10, default=OPEN,
        choices=((OPEN, 'Aperto'), (EXECUTED, 'Eseguito'), (CANCELLED, 'Annullato')))

    class Meta:
        ordering = ('-datetime', '-pk')
        indexes = [models.Index(fields=['status', 'crypto', 'choice', 'price'])]

    @property
    def remaining(self):
        return self.quantity - self.filled

    @property
    def filled_percent(self):
        return int(self.filled * 100 / self.quantity) if self.quantity else 0

    def __str__(self):
        return f'{self.choice} {self.quantity} {self.crypto} @ {self.price} €'


class Trade(models.Model):
    """One exchange between two orders. An order can be filled by several trades."""
    buy = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='buy_trades')
    sell = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='sell_trades')
    crypto = models.CharField(max_length=3, choices=CRYPTOS)
    price = money_field()
    quantity = money_field()
    total = money_field()
    datetime = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-datetime', '-pk')

    def __str__(self):
        return f'{self.quantity} {self.crypto} @ {self.price} €'
