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
python manage.py createsuperuser                  # facoltativo, per l'amministrazione: /admin/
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
| `ADMIN_PATH` | indirizzo segreto dell'amministrazione, per esempio `uffici-7f3k`; senza, l'amministrazione è spenta |
| `ALERT_EMAIL` | chi riceve gli avvisi sui tentativi di accesso (facoltativa) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD`, `EMAIL_FROM` | server di posta per gli avvisi (facoltative) |

```bash
python manage.py collectstatic --noinput
pip install gunicorn
gunicorn exchange.wsgi
```

La logica degli scambi è tutta in `app/services.py`.

## Sicurezza

- Chiavi e password stanno solo nelle variabili d'ambiente. Con `DJANGO_DEBUG=0` il sito non parte senza `DJANGO_SECRET_KEY`.
- Nel database le password sono solo hash (PBKDF2): nessuno può leggerle, nemmeno chi gestisce il sito.
- Dopo 5 password sbagliate in 15 minuti l'indirizzo viene bloccato (per IPv6 l'intera rete /64). Dal sesto tentativo parte un avviso: lo vedono il titolare dell'account al prossimo accesso e l'amministrazione, e arriva per email se è configurata.
- Limiti contro gli abusi, validi per tutti i processi del sito: 50 ordini aperti per utente, 60 ordini ogni 10 minuti, 10 registrazioni l'ora; prezzi, quantità e saldi fino a un miliardo.
- Chi dimentica la password la riceve nuova da chi gestisce il sito: `python manage.py changepassword nome-utente`.
- L'amministrazione risponde solo all'indirizzo scelto con `ADMIN_PATH`; tutte le pagine riservate danno «pagina non trovata» a chi non è autorizzato.
- Ognuno vede soltanto i propri ordini e scambi, e gli ordini riservati a lui. Il mercato mostra solo prezzi e quantità totali, senza nomi.
- Dietro un proxy imposta `BEHIND_PROXY=1`, altrimenti tutti i visitatori sembrano avere lo stesso indirizzo.
- Il file `db.sqlite3` non va nel repository né in una cartella servita dal sito.
