# Exchange crypto (simulato)

Exchange didattico con saldi simulati: BTC, ETH, DOT e ADA contro euro.

- Ordini di acquisto e vendita abbinati al miglior prezzo, anche in più parti
- Ordini privati riservati a un utente
- Gli ordini aperti impegnano il saldo
- Riepilogo di mercato, storico degli scambi e valore del portafoglio

## Avvio

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser                  # facoltativo, per /admin/
python manage.py runserver
```

Test: `python manage.py test`

## In produzione

| Variabile | Valore |
|---|---|
| `DJANGO_SECRET_KEY` | stringa lunga e casuale |
| `DJANGO_DEBUG` | `0` |
| `DJANGO_ALLOWED_HOSTS` | domini separati da virgola |
| `DJANGO_CSRF_ORIGINS` | `https://` + dominio, se il sito è in HTTPS |

```bash
python manage.py collectstatic --noinput
pip install gunicorn
gunicorn exchange.wsgi
```

La logica degli scambi è tutta in `app/services.py`.
