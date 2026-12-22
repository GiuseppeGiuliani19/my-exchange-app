import os
import random
import subprocess
import sys
from decimal import Decimal as D
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, connection
from django.test import RequestFactory, TestCase, override_settings

from . import accessi
from .models import AccessAlert, FailedLogin, Order, Trade, Wallet
from .security import blocked, record
from .services import OrderError, available, cancel_order, market_summary, place_order


class ExchangeTests(TestCase):
    def setUp(self):
        self.a, self.b, self.c = (User.objects.create_user(n, password='pw-Test-12345') for n in 'abc')
        cache.clear()
        self.addCleanup(cache.clear)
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

    def test_partial_fill(self):
        first = self.order(self.a, 'sell', qty='1', price='100')
        big = self.order(self.b, 'buy', qty='3', price='100')
        first.refresh_from_db()
        self.assertEqual((first.status, big.status, big.remaining), (Order.EXECUTED, Order.OPEN, D('2')))
        self.assertEqual(self.balances(self.b), (D('900'), D('3')))
        # Il resto rimane impegnato: 1000 - 100 spesi - 200 riservati
        self.assertEqual(available(Wallet.objects.get(profile=self.b), 'fiat'), D('700'))
        self.assertTrue(cancel_order(self.b, big.pk))
        self.assertEqual(self.balances(self.b), (D('900'), D('3')))

    def test_best_price_first_then_oldest(self):
        Wallet.objects.create(profile=self.c, btc_budget=D('5'))
        self.order(self.a, 'sell', price='110')
        old = self.order(self.a, 'sell', price='100')
        new = self.order(self.c, 'sell', price='100')
        self.order(self.b, 'buy', qty='1.5', price='120')
        trades = Trade.objects.order_by('pk')
        self.assertEqual([(t.sell, t.quantity, t.price) for t in trades],
                         [(old, D('1'), D('100')), (new, D('0.5'), D('100'))])

    def test_random_orders_never_create_or_destroy_money(self):
        rng = random.Random(7)
        Wallet.objects.create(profile=self.c, fiat_budget=D('500'), btc_budget=D('0.12345'))
        fields = ('fiat_budget', 'btc_budget')
        before = [sum(getattr(w, f) for w in Wallet.objects.all()) for f in fields]
        for _ in range(150):
            try:
                self.order(rng.choice((self.a, self.b, self.c)), rng.choice(('buy', 'sell')),
                           qty=str(D(rng.randint(1, 90000)) / 100000), price=str(D(rng.randint(5000000, 15000000)) / 100000))
            except OrderError:
                pass
            for wallet in Wallet.objects.all():
                for asset in ('fiat', 'btc'):
                    self.assertGreaterEqual(available(wallet, asset), 0)
        self.assertGreater(Trade.objects.count(), 20)
        self.assertEqual([sum(getattr(w, f) for w in Wallet.objects.all()) for f in fields], before)

    def test_market_summary_hides_private_orders(self):
        self.order(self.a, 'sell', price='50', reserved_for=self.b)
        self.order(self.a, 'sell', price='70')
        btc = market_summary()[0]
        self.assertEqual((btc['ask'], btc['bid'], btc['last']), (D('70'), None, None))
        self.assertNotContains(self.client.get('/'), '50,00')

    def test_order_too_small(self):
        with self.assertRaises(OrderError):
            self.order(self.a, 'buy', qty='0.00001', price='1')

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
        self.assertEqual(self.client.get('/profit_or_loss').status_code, 404)

    def test_everyone_sees_only_their_own_orders(self):
        for user, name in ((self.a, 'alessandra'), (self.b, 'benedetto'), (self.c, 'carmelina')):
            User.objects.filter(pk=user.pk).update(username=name)
        mine = self.order(self.a, 'sell', price='77', qty='0.4')
        self.order(self.b, 'sell', price='88', qty='0.3', reserved_for=self.c)
        self.order(self.b, 'buy', price='77', qty='0.1')
        urls = ('/', '/?crypto=btc', '/orders_executed', '/wallet', '/tutorial')

        def everything():
            return ''.join(self.client.get(url, follow=True).content.decode() for url in urls)
        page = everything()  # visitatore: né ordini né nomi
        for text in ('alessandra', 'benedetto', '88,00', 'I tuoi ordini'):
            self.assertNotIn(text, page)
        self.client.force_login(self.c)
        page = everything()  # vede il totale in vendita e l'ordine riservato a lei, non chi vende a 77
        self.assertNotIn('alessandra', page)
        self.assertIn('a te da benedetto', page)
        self.assertNotContains(self.client.get('/'), f'/order/{mine.pk}/cancel/')
        self.client.post(f'/order/{mine.pk}/cancel/')
        mine.refresh_from_db()
        self.assertEqual(mine.status, Order.OPEN)
        self.client.force_login(self.a)
        page = everything()  # la controparte dello scambio resta anonima
        self.assertIn('Vendita', page)
        self.assertNotIn('benedetto', page)
        self.assertNotIn('88,00', page)

    def test_order_from_the_website(self):
        self.order(self.a, 'sell', qty='1', price='100')
        self.client.login(username='b', password='pw-Test-12345')
        data = {'choice': 'buy', 'crypto': 'btc', 'quantity': '2', 'price': '100.50'}
        page = self.client.post('/order/new/', data, follow=True)
        self.assertContains(page, 'Eseguito al 50%')
        self.assertContains(self.client.get('/orders_executed'), 'Acquisto')
        self.assertContains(self.client.get('/wallet'), '1.200,00 €')
        self.assertContains(self.client.post('/order/new/', {**data, 'quantity': '99'}), 'insufficienti')
        self.assertContains(self.client.get('/?crypto=btc'), 'In acquisto')

    def test_huge_numbers_are_refused_and_the_market_stays_up(self):
        huge = '999999999999999.99999'
        self.client.force_login(self.a)
        order = {'choice': 'sell', 'crypto': 'btc', 'quantity': '0.00001', 'price': huge}
        for data in (order, {**order, 'choice': 'buy', 'quantity': huge}):
            self.assertContains(self.client.post('/order/new/', data), 'minore o uguale')
        with self.assertRaises(OrderError):
            self.order(self.a, 'sell', qty='0.00001', price=huge)
        self.client.force_login(self.c)
        zero = dict.fromkeys(('btc_budget', 'eth_budget', 'dot_budget', 'ada_budget'), '0')
        self.assertContains(self.client.post('/wallet/new/', {'fiat_budget': huge, **zero}), 'minore o uguale')
        for page in ('/', '/wallet'):
            self.assertEqual(self.client.get(page).status_code, 200)

    def test_largest_accepted_numbers_work(self):
        Wallet.objects.filter(profile=self.a).update(fiat_budget=D('1000000000'), btc_budget=D('1000000000'))
        self.order(self.a, 'sell', qty='1000000000', price='1000000000')
        self.client.force_login(self.a)
        for page in ('/', '/wallet', '/orders_executed'):
            self.assertEqual(self.client.get(page).status_code, 200)

    def test_open_orders_are_limited(self):
        first = [self.order(self.a, 'sell', qty='0.001', price=str(100 + n)) for n in range(50)][0]
        with self.assertRaises(OrderError):
            self.order(self.a, 'sell', qty='0.001')
        cancel_order(self.a, first.pk)
        self.order(self.a, 'sell', qty='0.001')  # annullandone uno si libera un posto
        self.order(self.b, 'buy', qty='0.001', price='50')  # gli altri utenti non c'entrano

    def test_repeated_orders_are_limited(self):
        self.client.force_login(self.a)
        for _ in range(61):
            page = self.client.post('/order/new/', {'choice': 'sell', 'crypto': 'btc', 'quantity': '0.001', 'price': '100'})
            cancel_order(self.a, Order.objects.first().pk)
        self.assertContains(page, 'Troppi ordini')
        self.assertEqual(Order.objects.count(), 60)


class SecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_superuser('capo', password='pw-Test-12345')

    def test_wrong_passwords_block_every_login_page(self):
        for n in range(5):
            self.client.post('/login/' if n % 2 else '/admin/login/', {'username': 'capo', 'password': 'no'})
        good = {'username': 'capo', 'password': 'pw-Test-12345'}
        self.assertContains(self.client.post('/login/', good), 'Troppi tentativi')
        self.client.post('/admin/login/', good)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.post('/login/', good, REMOTE_ADDR='203.0.113.5').status_code, 302)

    def test_registrations_are_limited(self):
        for n in range(12):
            self.client.post('/register/', {'username': f'utente{n}', 'email': f'u{n}@example.com',
                                            'password1': 'pw-Test-12345', 'password2': 'pw-Test-12345'})
        self.assertEqual(User.objects.count(), 11)

    def test_same_username_at_the_same_time(self):
        data = {'username': 'stesso', 'email': 'a@example.com', 'password1': 'pw-Test-12345', 'password2': 'pw-Test-12345'}
        with patch('app.views.RegisterForm.save', side_effect=IntegrityError):
            self.assertContains(self.client.post('/register/', data), 'già in uso')

    def test_headers(self):
        self.assertIn("default-src 'self'", self.client.get('/')['Content-Security-Policy'])

    def wrong_login(self, times, username='capo', ip='203.0.113.9'):
        for _ in range(times):
            self.client.post('/login/', {'username': username, 'password': 'PasswordProvata!'}, REMOTE_ADDR=ip)

    def test_alert_only_after_more_than_five_attempts(self):
        with self.assertNoLogs('accessi', 'WARNING'):
            self.wrong_login(5)
        self.assertFalse(AccessAlert.objects.exists())
        with self.assertLogs('accessi', 'WARNING') as log:
            self.wrong_login(1)
        self.assertIn('203.0.113.9', log.output[0])
        with self.assertNoLogs('accessi', 'WARNING'):
            self.wrong_login(80)  # un solo avviso, e il database non si riempie
        self.assertEqual((AccessAlert.objects.count(), FailedLogin.objects.count()), (1, 50))
        page = self.client.post('/login/', {'username': 'capo', 'password': 'pw-Test-12345'}, follow=True)
        self.assertContains(page, 'Attenzione: più di 5 tentativi')
        self.client.post('/logout/')
        page = self.client.post('/login/', {'username': 'capo', 'password': 'pw-Test-12345'}, follow=True)
        self.assertNotContains(page, 'Attenzione: più di 5 tentativi')

    def test_typed_names_stay_out_of_the_log(self):
        with self.assertLogs('accessi', 'WARNING') as log:
            self.wrong_login(6, username='PasswordScrittaQui!')
        self.assertIn('203.0.113.9', log.output[0])
        self.assertNotIn('PasswordScrittaQui!', ''.join(log.output))

    def test_guessing_usernames_is_limited(self):
        data = {'username': 'capo', 'email': 'x@example.com', 'password1': 'a', 'password2': 'b'}
        for _ in range(20):
            self.assertContains(self.client.post('/register/', data), 'già presente')
        page = self.client.post('/register/', data)
        self.assertContains(page, 'Troppe registrazioni')
        self.assertNotContains(page, 'già presente')

    def test_limits_are_shared_between_processes(self):
        request = RequestFactory().get('/')
        for _ in range(3):
            record(request, 'prova', 600)
        cache.clear()  # un altro processo non vede la memoria di questo
        self.assertTrue(blocked(request, 'prova', 3))
        self.assertFalse(blocked(request, 'altra', 3))

    def test_one_ipv6_network_counts_as_one_address(self):
        for n in range(1, 6):  # sempre la stessa connessione, ogni volta con un indirizzo diverso
            self.wrong_login(1, ip=f'2001:db8:0:1::{n}')
        good = {'username': 'capo', 'password': 'pw-Test-12345'}
        for ip, status in (('2001:db8:0:1:aaaa::9', 200), ('2001:db8:0:2::1', 302)):
            self.assertEqual(self.client.post('/login/', good, REMOTE_ADDR=ip).status_code, status, ip)

    def test_address_used_for_the_limits(self):
        for ip, counted in (('203.0.113.5', '203.0.113.5'), ('::ffff:203.0.113.5', '203.0.113.5'),
                            ('2001:db8:0:1:2:3:4:5', '2001:db8:0:1::/64'), ('non-un-indirizzo', 'non-un-indirizzo'), ('', '')):
            self.assertEqual(accessi.client_ip(RequestFactory().get('/', REMOTE_ADDR=ip)), counted)

    def test_many_addresses_against_one_account_raise_the_alert(self):
        with self.assertLogs('accessi', 'WARNING'):
            for n in range(6):
                self.wrong_login(1, ip=f'198.51.100.{n}')
        self.assertEqual(AccessAlert.objects.get().username, 'capo')

    @override_settings(EMAIL_HOST='posta.example.com', ALERT_EMAIL='gestore@example.com')
    def test_alert_is_sent_by_email(self):
        User.objects.filter(username='capo').update(email='titolare@example.com')
        with self.assertLogs('accessi', 'WARNING'):
            self.wrong_login(6)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['gestore@example.com', 'titolare@example.com'])
        with self.assertLogs('accessi', 'WARNING'), patch('app.accessi.send_mail', side_effect=OSError):
            self.wrong_login(6, ip='192.0.2.1')  # la posta che non risponde non blocca il sito

    def test_passwords_are_stored_only_as_hashes(self):
        self.client.post('/register/', {'username': 'nuovo', 'email': 'n@example.com',
                                        'password1': 'Segreta-98765', 'password2': 'Segreta-98765'})
        self.wrong_login(1, username='nuovo')
        self.assertTrue(User.objects.get(username='nuovo').password.startswith('pbkdf2_sha256$'))
        dump = '\n'.join(connection.connection.iterdump())
        self.assertIn('nuovo', dump)
        for secret in ('Segreta-98765', 'PasswordProvata!', 'pw-Test-12345'):
            self.assertNotIn(secret, dump)

    def test_admin_exists_only_at_the_chosen_address(self):
        self.assertEqual(settings.ADMIN_PATH, 'admin')  # predefinito durante lo sviluppo
        code = ("import django, os; django.setup(); from django.test import Client; "
                "print(*[Client().get(p, secure=True).status_code for p in ('/admin/login/', '/x7k2-uffici/login/')])")
        env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'exchange.settings', 'DJANGO_DEBUG': '0', 'DJANGO_SECRET_KEY': 'x' * 60,
               'DJANGO_ALLOWED_HOSTS': 'testserver', 'ADMIN_PATH': ''}
        for path, expected in (('', '404 404'), ('/x7k2-uffici/', '404 200')):
            env['ADMIN_PATH'] = path
            done = subprocess.run([sys.executable, '-W', 'ignore', '-c', code], env=env, cwd=settings.BASE_DIR, capture_output=True, text=True)
            self.assertEqual(done.stdout.strip(), expected, done.stderr[-600:])

    def test_no_page_reveals_the_admin_address(self):
        for path in ('/password_reset/', '/password_reset/done/', '/reset/MQ/abc-def/', '/reset/done/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.client.force_login(User.objects.get(username='capo'))
        page = self.client.get('/password_change/')
        self.assertContains(page, 'Cambia password')
        self.assertNotContains(page, 'href="/admin/')

    def change_password(self, old, new='Nuova-98765-pw'):
        return self.client.post('/password_change/', {'old_password': old, 'new_password1': new, 'new_password2': new}, follow=True)

    def test_change_password(self):
        self.client.force_login(User.objects.get(username='capo'))
        self.assertContains(self.change_password('pw-Test-12345'), 'Password cambiata')
        self.assertIn('_auth_user_id', self.client.session)
        self.assertTrue(User.objects.get(username='capo').check_password('Nuova-98765-pw'))

    def test_guessing_the_current_password_is_limited(self):
        self.client.force_login(User.objects.get(username='capo'))
        for _ in range(6):
            self.change_password('pw-Test-12345', new='123')  # nuova password troppo debole: non è un tentativo
        for _ in range(5):
            self.assertNotContains(self.change_password('sbagliata'), 'Troppi tentativi')
        self.assertContains(self.change_password('pw-Test-12345'), 'Troppi tentativi')
        self.assertTrue(User.objects.get(username='capo').check_password('pw-Test-12345'))

    def test_right_passwords_are_not_errors(self):
        for _ in range(12):
            self.client.logout()
            self.client.post('/login/', {'username': 'capo', 'password': 'pw-Test-12345'})
            self.assertIn('_auth_user_id', self.client.session)
        self.assertFalse(FailedLogin.objects.exists())
