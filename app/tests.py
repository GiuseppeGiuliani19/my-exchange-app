from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase

from .models import Order, Wallet
from .services import OrderError, cancel_order, place_order


class ExchangeTests(TestCase):
    def setUp(self):
        self.a, self.b, self.c = (User.objects.create_user(n, password='pw-Test-12345') for n in 'abc')
        for user in (self.a, self.b):
            Wallet.objects.create(profile=user, fiat_budget=D('1000'), btc_budget=D('2'))

    def order(self, user, choice, qty='1', price='100', **kw):
        return place_order(user, choice=choice, crypto='btc', quantity=D(qty), price=D(price), **kw)

    def balances(self, user):
        w = Wallet.objects.get(profile=user)
        return w.fiat_budget, w.btc_budget

    def test_trade_conserves_money_and_crypto(self):
        self.order(self.a, 'sell', price='90')
        self.assertEqual(self.order(self.b, 'buy', price='100').status, Order.EXECUTED)
        self.assertEqual(self.balances(self.a), (D('1090'), D('1')))
        self.assertEqual(self.balances(self.b), (D('910'), D('3')))

    def test_different_quantity_does_not_match(self):
        self.order(self.a, 'sell', qty='1')
        self.assertEqual(self.order(self.b, 'buy', qty='2').status, Order.OPEN)

    def test_no_self_trade(self):
        self.order(self.a, 'sell')
        self.assertEqual(self.order(self.a, 'buy').status, Order.OPEN)

    def test_open_orders_reserve_balance(self):
        self.order(self.a, 'sell', qty='2')
        with self.assertRaises(OrderError):
            self.order(self.a, 'sell', qty='1')

    def test_cancel_frees_balance_and_only_owner_can(self):
        order = self.order(self.a, 'sell', qty='2')
        self.assertFalse(cancel_order(self.b, order.pk))
        self.assertTrue(cancel_order(self.a, order.pk))
        self.order(self.a, 'sell', qty='2')

    def test_wallet_required_and_own_funds_only(self):
        with self.assertRaises(OrderError):
            self.order(self.c, 'buy')
        with self.assertRaises(OrderError):
            self.order(self.a, 'buy', price='1001')

    def test_private_order(self):
        Wallet.objects.create(profile=self.c, fiat_budget=D('1000'))
        self.order(self.a, 'sell', reserved_for=self.b)
        self.assertEqual(self.order(self.c, 'buy').status, Order.OPEN)
        self.assertEqual(self.order(self.b, 'buy').status, Order.EXECUTED)

    def test_pages(self):
        for url in ('/', '/tutorial', '/register/', '/login/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get('/wallet').status_code, 302)
        self.client.login(username='a', password='pw-Test-12345')
        self.order(self.a, 'sell')
        for url in ('/', '/wallet', '/order/new/', '/orders_executed'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get('/profit_or_loss').status_code, 302)
