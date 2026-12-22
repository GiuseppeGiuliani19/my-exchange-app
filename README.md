# Exchange crypto (simulato)

Exchange didattico con saldi simulati: BTC, ETH, DOT e ADA contro euro.

- Ordini di acquisto e vendita abbinati al miglior prezzo, anche in più parti
- Ordini privati riservati a un utente
- Gli ordini aperti impegnano il saldo
- Riepilogo di mercato, storico degli scambi e valore del portafoglio

## Avvio

```bash
python -m venv venv
venv\Scripts\activate                              # Windows
source venv/bin/activate                          # Linux e macOS
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser                  # facoltativo, per /admin/
python manage.py runserver
```

Test: `python manage.py test`

## In produzione

I comandi sono per un server Linux: `gunicorn` non funziona su Windows.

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

## Sicurezza

- Chiavi e password stanno solo nelle variabili d'ambiente. Con `DJANGO_DEBUG=0` il sito non parte senza `DJANGO_SECRET_KEY`.
- Dopo 10 password sbagliate in 15 minuti l'indirizzo viene bloccato, anche su `/admin/`. Il conteggio è in memoria: con più processi gunicorn vale per ogni processo, quindi in quel caso configura una cache condivisa (`CACHES`).
- Dietro un proxy imposta `BEHIND_PROXY=1`, altrimenti tutti i visitatori sembrano avere lo stesso indirizzo.
- Il file `db.sqlite3` non va nel repository né in una cartella servita dal sito.
