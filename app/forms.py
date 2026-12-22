from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Order, Wallet


class WalletForm(forms.ModelForm):
    class Meta:
        model = Wallet
        fields = ('fiat_budget', 'btc_budget', 'eth_budget', 'dot_budget', 'ada_budget')
        labels = {'fiat_budget': 'Euro', 'btc_budget': 'BTC', 'eth_budget': 'ETH',
                  'dot_budget': 'DOT', 'ada_budget': 'ADA'}


class OrderForm(forms.ModelForm):
    private_for = forms.CharField(
        required=False, label='Riservato a (username, facoltativo)')

    class Meta:
        model = Order
        fields = ('choice', 'crypto', 'quantity', 'price')
        labels = {'choice': 'Operazione', 'crypto': 'Criptovaluta',
                  'quantity': 'Quantità', 'price': 'Prezzo per unità (€)'}

    def clean_private_for(self):
        name = self.cleaned_data['private_for'].strip()
        if not name:
            return None
        user = User.objects.filter(username=name).first()
        if not user:
            raise forms.ValidationError('Utente inesistente.')
        return user


class RegisterForm(UserCreationForm):
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']
