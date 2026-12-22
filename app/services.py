"""Matching engine. All balance changes happen here, inside one transaction."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import Order, Wallet


class OrderError(Exception):
    pass


def available(wallet, asset):
    """Balance not already committed to open orders. `asset` is 'fiat' or a crypto."""
    open_orders = Order.objects.filter(profile=wallet.profile, status=Order.OPEN)
    if asset == 'fiat':
        reserved = open_orders.filter(choice=Order.BUY).aggregate(t=Sum('price'))['t']
    else:
        reserved = open_orders.filter(choice=Order.SELL, crypto=asset).aggregate(t=Sum('quantity'))['t']
    return getattr(wallet, f'{asset}_budget') - (reserved or Decimal('0'))


def _find_match(order):
    """Oldest best-priced opposite order for the same crypto and quantity (no partial fills)."""
    candidates = Order.objects.select_for_update().filter(
        status=Order.OPEN, crypto=order.crypto, quantity=order.quantity,
        choice=Order.SELL if order.choice == Order.BUY else Order.BUY,
    ).exclude(profile=order.profile).filter(
        Q(reserved_for=None) | Q(reserved_for=order.profile))
    if order.reserved_for_id:
        candidates = candidates.filter(profile=order.reserved_for)
    if order.choice == Order.BUY:
        return candidates.filter(price__lte=order.price).order_by('price', 'datetime').first()
    return candidates.filter(price__gte=order.price).order_by('-price', 'datetime').first()


@transaction.atomic
def place_order(user, *, choice, crypto, quantity, price, reserved_for=None):
    try:
        wallet = Wallet.objects.select_for_update().get(profile=user)
    except Wallet.DoesNotExist:
        raise OrderError('Prima di fare un ordine devi creare un portafoglio.')
    if quantity <= 0 or price <= 0:
        raise OrderError('Prezzo e quantità devono essere maggiori di zero.')
    if reserved_for == user:
        raise OrderError('Non puoi riservare un ordine a te stesso.')
    if choice == Order.BUY and price > available(wallet, 'fiat'):
        raise OrderError('Fondi in euro insufficienti (considera anche gli ordini aperti).')
    if choice == Order.SELL and quantity > available(wallet, crypto):
        raise OrderError(f'Non possiedi abbastanza {crypto.upper()} (considera anche gli ordini aperti).')

    order = Order.objects.create(
        profile=user, choice=choice, crypto=crypto, quantity=quantity,
        price=price, reserved_for=reserved_for)
    other = _find_match(order)
    if other:
        _execute(order, other)
    return order


def _execute(new, resting):
    buy, sell = (new, resting) if new.choice == Order.BUY else (resting, new)
    wallets = {w.profile_id: w for w in Wallet.objects.select_for_update().filter(
        profile_id__in=[buy.profile_id, sell.profile_id])}
    buyer, seller = wallets[buy.profile_id], wallets[sell.profile_id]
    total = resting.price  # trade at the price already in the book
    field = f'{new.crypto}_budget'
    # Balances may have been edited (admin) since the resting order was placed.
    if buyer.fiat_budget < total or getattr(seller, field) < new.quantity:
        return
    buyer.fiat_budget -= total
    seller.fiat_budget += total
    setattr(buyer, field, getattr(buyer, field) + new.quantity)
    setattr(seller, field, getattr(seller, field) - new.quantity)
    buyer.save()
    seller.save()
    now = timezone.now()
    for order, profit in ((buy, -total), (sell, total)):
        order.status, order.profit, order.date_executed = Order.EXECUTED, profit, now
        order.save()


def cancel_order(user, pk):
    return Order.objects.filter(pk=pk, profile=user, status=Order.OPEN).update(status=Order.CANCELLED)
