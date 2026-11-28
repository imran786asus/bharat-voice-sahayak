# Bharat Voice Sahayak

**Boliye, hisaab ban jayega — speak, and your shop accounts are done.**

A voice-first daily helper for small shopkeepers, street vendors and home-based sellers in India. Built by **Imran Hussain**, solo builder, Hyderabad, India, for the Scaler HackOS / Wispr *Build for Bharat* challenge (Round 2 prototype).

## The problem

Millions of small Indian shops run on credit (*udhaar*). The shopkeeper writes sales, credit and stock in a paper notebook — or tries to remember. English-typing apps don't work for them: many are far more comfortable speaking Hindi, Telugu or Hinglish than typing in English. Entries get missed, credit is forgotten, and money is lost quietly every day.

## Who it is for

- Kirana / general-store owners, street vendors and home-based sellers in India
- People who speak Hindi, Telugu or English/Hinglish, but do not type comfortably in English
- Shops that sell on credit to regular, known customers

## What it does

Say one sentence, and the day's accounts update:

| You say | What happens |
|---|---|
| "Ramesh took rice and oil for 420 rupees on credit" | Credit entry added to Ramesh's ledger |
| "Sold milk and bread for 95 rupees" | Cash sale recorded |
| "Received 500 rupees from Ramesh" | Payment recorded; Ramesh's outstanding balance falls |
| "Add 10 rice to stock" | Stock increases |

- The app **speaks back a confirmation** before saving — *"Ramesh, credit, rice and oil, 420 rupees. Save it?"* — and saves only when the shopkeeper taps **Save**.
- If the amount is missing or unclear, the app **asks instead of guessing**. Unknown customer names are created when the entry is confirmed.
- **Views:** Home (today's totals, big mic button, language selector) · Sales · Credit ledger (per-customer outstanding, with a one-tap polite **reminder** in the customer's language — Hindi, Telugu or English — that is spoken aloud and copied) · Stock · Day Summary (sales, credit given, payments received, biggest outstanding, with a **Speak summary** button).
- Seeded with 12 customers, 20 common kirana products, and a few of today's entries, so the summary is alive from the first minute.

## How to run

No secret keys, no accounts. You only need Docker:

```bash
docker compose up
```

Then open **http://localhost:8000** in Chrome.

Without Docker (any machine with Python 3):

```bash
python3 app.py
# open http://localhost:8000
```

### Where your data is stored

The app picks its storage automatically at startup (watch for the
`Storage: ...` line in the log):

**(a) Default — SQLite (no setup).** With no environment variables set, data
is stored locally in a SQLite file (`data/sahayak.db`; in Docker, that lives
in the `sahayak-data` volume). Customers, stock and entries **persist across
restarts** — restarting the app no longer wipes the shop's accounts. The
sample shop (12 customers, 20 products, a few entries) is seeded only on the
very first run, when the database is empty.

**(b) Postgres — Supabase or any Postgres.** Set `DATABASE_URL` to a Postgres
connection string and the app uses that database instead (same tables, same
behaviour, data persists in Postgres):

```bash
DATABASE_URL=postgresql://user:password@host:5432/dbname docker compose up
```

For Supabase, use the **pooler** connection string (Dashboard → Settings →
Database → Connection string). See `.env.example`. Inside Docker the
`psycopg` driver is installed automatically from `requirements.txt`; outside
Docker, run `pip install -r requirements.txt` first if you set `DATABASE_URL`
(the SQLite mode needs no installs at all). `SUPABASE_DB_URL` and
`POSTGRES_URL` are also accepted if `DATABASE_URL` is not set.

## How to test the voice flow

1. Open http://localhost:8000 in **Chrome** and allow microphone access when asked.
2. Pick a language: English/Hinglish (`en-IN`), Hindi (`hi-IN`) or Telugu (`te-IN`).
3. Tap the big mic button and say: **"Ramesh took rice and oil for 420 rupees on credit"**
4. The app shows the parsed entry and *speaks* the confirmation. Tap **Save it**.
5. Open **Credit Ledger** — Ramesh Kumar's outstanding has increased. Tap **Reminder** to hear the polite reminder.
6. Try the other three: **"Sold milk and bread for 95 rupees"**, **"Received 500 rupees from Ramesh"** (watch his balance fall), **"Add 10 rice to stock"** (check the Stock tab).
7. Try leaving the amount out — **"Ramesh took rice on credit"** — the app asks for the amount instead of saving a wrong entry.
8. **No microphone?** Use the text box on the Home screen. It runs the *exact same* parsing and confirmation flow — type any sentence above and tap **Understand**. Judges can also test the API directly:

```bash
curl -X POST http://localhost:8000/api/parse -H 'Content-Type: application/json' \
  -d '{"text":"Ramesh took rice and oil for 420 rupees on credit"}'
curl http://localhost:8000/api/summary
```

## Architecture

Deliberately small and dependable — a working prototype, not a mockup:

- **Backend:** `app.py` — Python 3 (`http.server`). Zero API keys, so `docker compose up` just works.
- **Frontend:** one page (`static/index.html`) served by the same service on port 8000.
- **Voice:** the browser's Web Speech API — `webkitSpeechRecognition` for listening (language selectable) and `speechSynthesis` for spoken confirmations, reminders and the day summary. No external AI service.
- **Parser:** rule-based sentence parser in the backend (`/api/parse`) covering credit, cash sale, payment and stock patterns, with clarification instead of guessing.
- **Data:** one storage layer with two backends — Postgres (Supabase or any Postgres) when `DATABASE_URL` is set, otherwise a local SQLite file (`data/sahayak.db`). Tables: `customers`, `stock`, `entries`. Data **persists across restarts** on both backends; the sample shop (12 customers, 20 products, sample entries) is seeded only when the database is empty.
- **Docker:** one service in `docker-compose.yml`, `python:3.12-slim` image, port 8000, SQLite data kept in a named volume.

## What we learned / limitations

- **Confirm-before-save is the product.** Speech recognition in a noisy shop, with mixed languages and accents, *will* make mistakes. A spoken read-back plus one tap turned errors from silent data loss into a two-second check.
- **Asking beats guessing.** A missing amount is common in natural speech. Clarifying questions keep the ledger trustworthy.
- Voice recognition quality depends on the browser (Chrome is best) and an internet connection for the browser's speech service; the text fallback covers both cases, and the parser itself works fully offline.
- Data now persists (SQLite by default, Postgres when `DATABASE_URL` is set); per-shop accounts and login are still a production next step.
- Reminders are generated and copied/spoken; sending them over WhatsApp automatically is a next step, not part of this prototype.

## Dependencies

- Docker (or Python 3.10+ to run without Docker)
- Chrome (recommended) for microphone speech recognition
- SQLite mode: nothing else — SQLite is part of Python's standard library.
- Postgres mode only: the `psycopg` driver (in `requirements.txt`, installed automatically by the Docker build) and a Postgres database (e.g. a free Supabase project) to point `DATABASE_URL` at.
- No API keys, no paid services, no secrets in the repo (`.env` is git-ignored; see `.env.example`).

---

*Author: Imran Hussain — solo builder, Hyderabad, India.*
