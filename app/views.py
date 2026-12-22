from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import OrderForm, RegisterForm, WalletForm
from .models import CRYPTOS, Order, Trade, Wallet
from .security import blocked, record
from .services import OrderError, available, cancel_order, last_prices, market_summary, place_order


def orders(request):
    book = Order.objects.filter(status=Order.OPEN).select_related('profile', 'reserved_for')
    visible = Q(reserved_for=None)
    if request.user.is_authenticated:
        visible |= Q(reserved_for=request.user) | Q(profile=request.user)
    selected = request.GET.get('crypto')
    if selected in dict(CRYPTOS):
        book = book.filter(crypto=selected)
    else:
        selected = ''
    book = book.filter(visible)
    return render(request, 'app/orders.html', {
        'market': market_summary(), 'cryptos': CRYPTOS, 'selected': selected,
        'sides': [('Vendite', book.filter(choice=Order.SELL).order_by('crypto', 'price', 'datetime')),
                  ('Acquisti', book.filter(choice=Order.BUY).order_by('crypto', '-price', 'datetime'))]})


@login_required
def orders_executed(request):
    trades = (Trade.objects.filter(Q(buy__profile=request.user) | Q(sell__profile=request.user))
              .select_related('buy__profile', 'sell__profile'))
    rows = [{'trade': t, 'bought': t.buy.profile_id == request.user.pk,
             'other': t.sell.profile if t.buy.profile_id == request.user.pk else t.buy.profile}
            for t in trades]
    return render(request, 'app/orders_executed.html', {
        'rows': rows, 'orders': Order.objects.filter(profile=request.user)[:50]})


@login_required
def order_new(request):
    form = OrderForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            order = place_order(
                request.user, choice=data['choice'], crypto=data['crypto'],
                quantity=data['quantity'], price=data['price'],
                reserved_for=data['private_for'])
        except OrderError as error:
            form.add_error(None, str(error))
        else:
            if order.status == Order.EXECUTED:
                text = 'Ordine eseguito!'
            elif order.filled:
                text = f'Eseguito al {order.filled_percent}%: il resto è aperto in attesa di una controparte.'
            else:
                text = 'Ordine inserito: è aperto in attesa di una controparte.'
            messages.success(request, text)
            return redirect('orders')
    return render(request, 'app/form.html', {
        'form': form, 'title': 'Nuovo ordine', 'button': 'Invia ordine',
        'hint': 'Il prezzo è per una unità. L\'ordine può essere eseguito anche in più parti.'})


@login_required
@require_POST
def order_cancel(request, pk):
    if cancel_order(request.user, pk):
        messages.success(request, 'Ordine annullato.')
    return redirect('orders')


@login_required
def wallet(request):
    mine = Wallet.objects.filter(profile=request.user).first()
    rows, total = [], 0
    if mine:
        prices = {'fiat': 1, **last_prices()}
        for asset in ('fiat', 'btc', 'eth', 'dot', 'ada'):
            balance = getattr(mine, f'{asset}_budget')
            value = balance * prices[asset] if asset in prices else None
            total += value or 0
            rows.append({'name': 'EUR' if asset == 'fiat' else asset.upper(), 'balance': balance,
                         'free': available(mine, asset), 'value': value})
    return render(request, 'app/wallet.html', {'wallet': mine, 'rows': rows, 'total': total})


@login_required
def wallet_new(request):
    if Wallet.objects.filter(profile=request.user).exists():
        messages.error(request, 'Hai già un portafoglio.')
        return redirect('wallet')
    form = WalletForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        new = form.save(commit=False)
        new.profile = request.user
        try:
            with transaction.atomic():
                new.save()
        except IntegrityError:  # doppio clic: il portafoglio esiste già
            messages.error(request, 'Hai già un portafoglio.')
        else:
            messages.success(request, 'Portafoglio creato.')
        return redirect('wallet')
    return render(request, 'app/form.html', {
        'form': form, 'title': 'Nuovo portafoglio', 'button': 'Salva',
        'hint': 'Saldi simulati, massimo 5 decimali.'})


def tutorial(request):
    return render(request, 'app/tutorial.html')


def register(request):
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and blocked(request, 'register', 10):
        form.add_error(None, 'Troppe registrazioni da questo indirizzo: riprova più tardi.')
    elif request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:  # lo stesso nome inviato due volte nello stesso istante
            form.add_error('username', 'Questo nome utente è già in uso.')
        else:
            record(request, 'register', 60 * 60)
            messages.success(request, 'Registrazione completata, ora accedi.')
            return redirect('login')
    return render(request, 'app/form.html', {'form': form, 'title': 'Registrati', 'button': 'Crea account'})


@staff_member_required
def profit_or_loss(request):
    """Administrator report: executed trades of every user."""
    rows = []
    for trade in Trade.objects.select_related('buy__profile', 'sell__profile'):
        for order, sign in ((trade.buy, -1), (trade.sell, 1)):
            rows.append({
                'user': order.profile.username, 'crypto': trade.crypto, 'choice': order.choice,
                'quantity': str(trade.quantity), 'profit': str(sign * trade.total),
                'executed': trade.datetime})
    return JsonResponse(rows, safe=False)
