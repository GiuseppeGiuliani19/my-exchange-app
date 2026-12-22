from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import OrderForm, RegisterForm, WalletForm
from .models import Order, Wallet
from .services import OrderError, available, cancel_order, place_order


def orders(request):
    book = Order.objects.filter(status=Order.OPEN).select_related('profile', 'reserved_for')
    visible = Q(reserved_for=None)
    if request.user.is_authenticated:
        visible |= Q(reserved_for=request.user) | Q(profile=request.user)
    return render(request, 'app/orders.html', {'orders': book.filter(visible)})


@login_required
def orders_executed(request):
    mine = Order.objects.filter(profile=request.user, status=Order.EXECUTED)
    return render(request, 'app/orders_executed.html', {'orders': mine.order_by('-date_executed')})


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
            messages.success(request, 'Ordine eseguito!' if order.status == Order.EXECUTED
                             else 'Ordine inserito: è aperto in attesa di una controparte.')
            return redirect('orders')
    return render(request, 'app/form.html', {
        'form': form, 'title': 'Nuovo ordine', 'button': 'Invia ordine',
        'hint': 'Un ordine si esegue con uno opposto della stessa quantità.'})


@login_required
@require_POST
def order_cancel(request, pk):
    if cancel_order(request.user, pk):
        messages.success(request, 'Ordine annullato.')
    return redirect('orders')


@login_required
def wallet(request):
    mine = Wallet.objects.filter(profile=request.user).first()
    rows = []
    if mine:
        for asset in ('fiat', 'btc', 'eth', 'dot', 'ada'):
            rows.append(('EUR' if asset == 'fiat' else asset.upper(),
                         getattr(mine, f'{asset}_budget'), available(mine, asset)))
    return render(request, 'app/wallet.html', {'wallet': mine, 'rows': rows})


@login_required
def wallet_new(request):
    if Wallet.objects.filter(profile=request.user).exists():
        messages.error(request, 'Hai già un portafoglio.')
        return redirect('wallet')
    form = WalletForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        new = form.save(commit=False)
        new.profile = request.user
        new.save()
        messages.success(request, 'Portafoglio creato.')
        return redirect('wallet')
    return render(request, 'app/form.html', {
        'form': form, 'title': 'Nuovo portafoglio', 'button': 'Salva',
        'hint': 'Saldi simulati, massimo 5 decimali.'})


def tutorial(request):
    return render(request, 'app/tutorial.html')


def register(request):
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Registrazione completata, ora accedi.')
        return redirect('login')
    return render(request, 'app/form.html', {'form': form, 'title': 'Registrati', 'button': 'Crea account'})


@staff_member_required
def profit_or_loss(request):
    """Administrator report: executed trades of every user."""
    executed = Order.objects.filter(status=Order.EXECUTED).select_related('profile')
    return JsonResponse([{
        'user': o.profile.username, 'crypto': o.crypto, 'choice': o.choice,
        'quantity': str(o.quantity), 'profit': str(o.profit),
        'executed': o.date_executed,
    } for o in executed], safe=False)
