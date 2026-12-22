"""Matching engine. All balance changes happen here, inside one transaction."""
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from django.db import transaction
from django.db.models import F, Max, Min, Q, Sum

from .models import CRYPTOS, MAX_AMOUNT, Order, Trade, Wallet

STEP = Decimal('0.00001')
MIN_TOTAL = Decimal('0.01')
MAX_OPEN = 50  # ordini aperti per utente: ognuno occupa una riga del mercato visto da tutti


class OrderError(Exception):
    pass


def cost(price, quantity, rounding=ROUND_DOWN):
    return (price * quantity).quantize(STEP, rounding=rounding)


def available(wallet, asset):
    """Balance not already committed to open orders. `asset` is 'fiat' or a crypto."""
    open_orders = Order.objects.filter(profile=wallet.profile, status=Order.OPEN)
    if asset == 'fiat':
        # Rounded up here and down when trading, so partial fills never exceed the reserve.
        reserved = sum((cost(o.price, o.remaining, ROUND_UP) for o in open_orders.filter(choice=Order.BUY)),
                       Decimal('0'))
    else:
        reserved = open_orders.filter(choice=Order.SELL, crypto=asset).aggregate(
            t=Sum(F('quantity') - F('filled')))['t'] or Decimal('0')
    return getattr(wallet, f'{asset}_budget') - reserved


def _candidates(order):
    """Opposite orders that can match, best price first, then oldest."""
    found = Order.objects.select_for_update().filter(
        status=Order.OPEN, crypto=order.crypto,
        choice=Order.SELL if order.choice == Order.BUY else Order.BUY,
    ).exclude(profile=order.profile).filter(Q(reserved_for=None) | Q(reserved_for=order.profile))
    if order.reserved_for_id:
        found = found.filter(profile=order.reserved_for)
    if order.choice == Order.BUY:
        return found.filter(price__lte=order.price).order_by('price', 'datetime', 'pk')
    return found.filter(price__gte=order.price).order_by('-price', 'datetime', 'pk')


@transaction.atomic
def place_order(user, *, choice, crypto, quantity, price, reserved_for=None):
    try:
        wallet = Wallet.objects.select_for_update().get(profile=user)
    except Wallet.DoesNotExist:
        raise OrderError('Prima di fare un ordine devi creare un portafoglio.')
    if quantity <= 0 or price <= 0:
        raise OrderError('Prezzo e quantità devono essere maggiori di zero.')
    if max(quantity, price) > MAX_AMOUNT:
        raise OrderError('Prezzo e quantità possono arrivare al massimo a un miliardo.')
    if cost(price, quantity) < MIN_TOTAL:
        raise OrderError('Il valore dell\'ordine deve essere di almeno 1 centesimo.')
    if reserved_for == user:
        raise OrderError('Non puoi riservare un ordine a te stesso.')
    if Order.objects.filter(profile=user, status=Order.OPEN).count() >= MAX_OPEN:
        raise OrderError(f'Hai già {MAX_OPEN} ordini aperti: annullane uno per farne altri.')
    if choice == Order.BUY and cost(price, quantity, ROUND_UP) > available(wallet, 'fiat'):
        raise OrderError('Fondi in euro insufficienti (considera anche gli ordini aperti).')
    if choice == Order.SELL and quantity > available(wallet, crypto):
        raise OrderError(f'Non possiedi abbastanza {crypto.upper()} (considera anche gli ordini aperti).')

    order = Order.objects.create(
        profile=user, choice=choice, crypto=crypto, quantity=quantity,
        price=price, reserved_for=reserved_for)
    for other in _candidates(order):
        _trade(order, other)
        if order.status != Order.OPEN:
            break
    return order


def _trade(new, resting):
    """Exchange as much as both orders allow, at the price already in the book."""
    buy, sell = (new, resting) if new.choice == Order.BUY else (resting, new)
    wallets = {w.profile_id: w for w in Wallet.objects.select_for_update().filter(
        profile_id__in=[buy.profile_id, sell.profile_id])}
    if len(wallets) < 2:
        return
    buyer, seller = wallets[buy.profile_id], wallets[sell.profile_id]
    quantity = min(new.remaining, resting.remaining)
    total = cost(resting.price, quantity)
    field = f'{new.crypto}_budget'
    # Balances may have been edited (admin) since the resting order was placed.
    if buyer.fiat_budget < total or getattr(seller, field) < quantity:
        return
    buyer.fiat_budget -= total
    seller.fiat_budget += total
    setattr(buyer, field, getattr(buyer, field) + quantity)
    setattr(seller, field, getattr(seller, field) - quantity)
    buyer.save()
    seller.save()
    for order in (buy, sell):
        order.filled += quantity
        if order.remaining == 0:
            order.status = Order.EXECUTED
        order.save()
    Trade.objects.create(buy=buy, sell=sell, crypto=new.crypto, price=resting.price,
                         quantity=quantity, total=total)


def cancel_order(user, pk):
    """The part already exchanged stays valid: only the remainder is cancelled."""
    return Order.objects.filter(pk=pk, profile=user, status=Order.OPEN).update(status=Order.CANCELLED)


def last_prices():
    prices = {}
    for crypto, _ in CRYPTOS:
        trade = Trade.objects.filter(crypto=crypto).first()
        if trade:
            prices[crypto] = trade.price
    return prices


def market_summary():
    """Best offers and recent price line for each crypto; private orders are left out."""
    public = Order.objects.filter(status=Order.OPEN, reserved_for=None)
    last, rows = last_prices(), []
    for crypto, label in CRYPTOS:
        book = public.filter(crypto=crypto)
        history = [t.price for t in Trade.objects.filter(crypto=crypto)[:30]][::-1]
        rows.append({
            'label': label, 'last': last.get(crypto),
            'bid': book.filter(choice=Order.BUY).aggregate(v=Max('price'))['v'],
            'ask': book.filter(choice=Order.SELL).aggregate(v=Min('price'))['v'],
            'line': sparkline(history),
        })
    return rows


def market_depth(crypto=''):
    """Quantità in vendita e in acquisto a ogni prezzo: mai chi ha fatto gli ordini, né quando o quanti sono."""
    book = Order.objects.filter(status=Order.OPEN, reserved_for=None)
    if crypto:
        book = book.filter(crypto=crypto)
    levels = book.order_by().values('crypto', 'choice', 'price').annotate(total=Sum(F('quantity') - F('filled')))
    labels = dict(CRYPTOS)
    rows = [{**level, 'label': labels[level['crypto']]} for level in levels]
    return [('In vendita', sorted((r for r in rows if r['choice'] == Order.SELL), key=lambda r: (r['crypto'], r['price']))),
            ('In acquisto', sorted((r for r in rows if r['choice'] == Order.BUY), key=lambda r: (r['crypto'], -r['price'])))]


def sparkline(prices, width=120, height=32):
    """Points for an SVG polyline; empty when there is no trend to draw."""
    if len(prices) < 2:
        return ''
    low, high = min(prices), max(prices)
    if low == high:  # flat line in the middle
        return f'0,{height / 2} {width},{height / 2}'
    span = high - low
    return ' '.join(
        f'{i * width / (len(prices) - 1):.1f},{float((high - p) / span) * (height - 4) + 2:.1f}'
        for i, p in enumerate(prices))
