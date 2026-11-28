#!/usr/bin/env python3
"""Bharat Voice Sahayak — voice-first daily helper for small Indian shops.

Serves a single-page frontend and a small JSON API.
Storage: Postgres (Supabase or any Postgres) when DATABASE_URL is set,
otherwise a local SQLite file that persists across restarts.
Run:  python3 app.py   (or: docker compose up)
"""
import json
import os
import re
import sqlite3
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
PORT = 8000
TODAY = date.today().isoformat()

# ---------------------------------------------------------------- seed data
CUSTOMERS = [
    {"name": "Ramesh Kumar", "language": "hi"},
    {"name": "Suresh Yadav", "language": "hi"},
    {"name": "Priya Sharma", "language": "en"},
    {"name": "Anil Verma", "language": "hi"},
    {"name": "Kavitha Reddy", "language": "te"},
    {"name": "Ravi Teja", "language": "te"},
    {"name": "Lakshmi Devi", "language": "te"},
    {"name": "Farhan Sheikh", "language": "en"},
    {"name": "Sunita Patel", "language": "hi"},
    {"name": "Vikram Singh", "language": "hi"},
    {"name": "Meena Kumari", "language": "hi"},
    {"name": "Arjun Nair", "language": "en"},
]

PRODUCTS = [
    ("Rice", 42), ("Sunflower Oil", 18), ("Sugar", 25), ("Wheat Flour (Atta)", 20),
    ("Toor Dal", 15), ("Milk", 30), ("Eggs", 60), ("Bread", 22),
    ("Tea Powder", 12), ("Coffee Powder", 8), ("Soap", 35), ("Shampoo", 16),
    ("Detergent", 14), ("Biscuits", 48), ("Salt", 20), ("Onions", 28),
    ("Potatoes", 32), ("Tomatoes", 19), ("Instant Noodles", 40), ("Ghee", 9),
]

SEED_ENTRIES = [
    # (type, customer, items, amount, qty, item, raw)
    ("sale", None, "milk and bread", 95, 0, "", "Sold milk and bread for 95 rupees"),
    ("credit", "Ramesh Kumar", "rice and oil", 420, 0, "",
     "Ramesh took rice and oil for 420 rupees on credit"),
    ("credit", "Kavitha Reddy", "sugar and tea powder", 260, 0, "",
     "Kavitha took sugar and tea powder for 260 rupees on credit"),
    ("sale", None, "eggs", 84, 0, "", "Sold eggs for 84 rupees"),
    ("payment", "Ramesh Kumar", "", 200, 0, "", "Received 200 rupees from Ramesh"),
]

# ------------------------------------------------------------------- storage
# One store interface over two backends. SQL is written once with "?"
# placeholders and translated to "%s" for Postgres. A single connection
# guarded by a lock keeps the threaded HTTP server safe on both backends.


class Store:
    backend = "base"

    def __init__(self):
        self.lock = threading.Lock()
        self.conn = None

    # -- low-level helpers -------------------------------------------------
    def _sql(self, sql):
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def _query(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), params)
        return cur.fetchall()

    def _query_one(self, sql, params=()):
        rows = self._query(sql, params)
        return rows[0] if rows else None

    def _execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), params)
        self.conn.commit()
        return cur

    def _insert(self, sql, params=()):
        if self.backend == "postgres":
            cur = self._execute(sql + " RETURNING id", params)
            return cur.fetchone()[0]
        cur = self._execute(sql, params)
        return cur.lastrowid

    # -- schema + seed ------------------------------------------------------
    def init_schema(self):
        pk = "SERIAL PRIMARY KEY" if self.backend == "postgres" else \
            "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self.lock:
            self._execute(f"CREATE TABLE IF NOT EXISTS customers "
                          f"(id {pk}, name TEXT, language TEXT)")
            self._execute(f"CREATE TABLE IF NOT EXISTS stock "
                          f"(id {pk}, name TEXT, qty INTEGER)")
            self._execute(f"CREATE TABLE IF NOT EXISTS entries "
                          f"(id {pk}, entry_date TEXT, type TEXT, customer TEXT, "
                          f"items TEXT, amount INTEGER, qty INTEGER, item TEXT, raw TEXT)")
            self.seed_if_empty()

    def seed_if_empty(self):
        """Seed customers/products/sample entries only on a truly empty DB."""
        if self._query_one("SELECT COUNT(*) FROM customers")[0] == 0:
            for c in CUSTOMERS:
                self._execute("INSERT INTO customers (name, language) VALUES (?, ?)",
                              (c["name"], c["language"]))
            for name, qty in PRODUCTS:
                self._execute("INSERT INTO stock (name, qty) VALUES (?, ?)", (name, qty))
        if self._query_one("SELECT COUNT(*) FROM entries")[0] == 0:
            for type_, customer, items, amount, qty, item, raw in SEED_ENTRIES:
                self._execute(
                    "INSERT INTO entries (entry_date, type, customer, items, amount, "
                    "qty, item, raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (TODAY, type_, customer, items, amount, qty, item, raw))

    # -- app-facing interface ----------------------------------------------
    def add_entry(self, type_, customer=None, items="", amount=0, qty=0, item="", raw=""):
        with self.lock:
            eid = self._insert(
                "INSERT INTO entries (entry_date, type, customer, items, amount, "
                "qty, item, raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (TODAY, type_, customer, items, amount, qty, item, raw))
            if type_ == "stock" and item:
                row = self._query_one("SELECT id FROM stock WHERE LOWER(name) = LOWER(?)",
                                      (item,))
                if row:
                    self._execute("UPDATE stock SET qty = qty + ? WHERE id = ?",
                                  (qty, row[0]))
                else:
                    self._execute("INSERT INTO stock (name, qty) VALUES (?, ?)",
                                  (item.title(), qty))
        return {"id": eid, "date": TODAY, "type": type_, "customer": customer,
                "items": items, "amount": amount, "qty": qty, "item": item, "raw": raw}

    def all_entries(self):
        with self.lock:
            rows = self._query(
                "SELECT id, entry_date, type, customer, items, amount, qty, item, raw "
                "FROM entries ORDER BY id")
        return [{"id": r[0], "date": r[1], "type": r[2], "customer": r[3],
                 "items": r[4], "amount": r[5], "qty": r[6], "item": r[7], "raw": r[8]}
                for r in rows]

    def all_customers(self):
        with self.lock:
            rows = self._query("SELECT name, language FROM customers ORDER BY id")
        return [{"name": r[0], "language": r[1]} for r in rows]

    def get_customer(self, name):
        """Exact (case-insensitive) name match, or None."""
        with self.lock:
            row = self._query_one(
                "SELECT name, language FROM customers WHERE LOWER(name) = LOWER(?)",
                (name,))
        return {"name": row[0], "language": row[1]} if row else None

    def add_customer(self, name, language="en"):
        with self.lock:
            self._execute("INSERT INTO customers (name, language) VALUES (?, ?)",
                          (name, language))
        return {"name": name, "language": language}

    def all_stock(self):
        with self.lock:
            rows = self._query("SELECT name, qty FROM stock ORDER BY name")
        return [{"name": r[0], "qty": r[1]} for r in rows]


class SQLiteStore(Store):
    backend = "sqlite"

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.init_schema()

    def describe(self):
        return f"SQLite ({self.path})"


class PostgresStore(Store):
    backend = "postgres"

    def __init__(self, url):
        super().__init__()
        try:
            import psycopg
        except ImportError:
            print("ERROR: DATABASE_URL is set (Postgres mode), but the 'psycopg' "
                  "driver is not installed.\n"
                  "Fix: pip install -r requirements.txt\n"
                  "Or unset DATABASE_URL to use the local SQLite store instead.",
                  file=sys.stderr)
            sys.exit(1)
        parsed = urlparse(url)
        self.host = parsed.hostname or "localhost"
        self.dbname = (parsed.path or "/").lstrip("/") or "postgres"
        try:
            self.conn = psycopg.connect(url)
        except Exception:
            print(f"ERROR: DATABASE_URL is set, but connecting to Postgres at "
                  f"host {self.host}, db {self.dbname} failed. Check the server is "
                  f"reachable and the connection string is correct, or unset "
                  f"DATABASE_URL to use the local SQLite store instead.",
                  file=sys.stderr)
            sys.exit(1)
        self.init_schema()

    def describe(self):
        return f"Postgres (host {self.host}, db {self.dbname})"


def make_store():
    url = (os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URL")
           or os.environ.get("POSTGRES_URL") or "")
    if url.startswith(("postgres://", "postgresql://")):
        return PostgresStore(url)
    path = os.environ.get("SQLITE_PATH") or str(ROOT / "data" / "sahayak.db")
    return SQLiteStore(path)


store = make_store()


def add_entry(type_, customer=None, items="", amount=0, qty=0, item="", raw=""):
    return store.add_entry(type_, customer=customer, items=items, amount=amount,
                           qty=qty, item=item, raw=raw)


def outstanding():
    out = {}
    for e in store.all_entries():
        if e["type"] == "credit" and e["customer"]:
            out[e["customer"]] = out.get(e["customer"], 0) + e["amount"]
        if e["type"] == "payment" and e["customer"]:
            out[e["customer"]] = out.get(e["customer"], 0) - e["amount"]
    return {k: v for k, v in out.items() if v != 0}


def summary():
    entries = store.all_entries()
    sales = sum(e["amount"] for e in entries if e["type"] == "sale")
    credit = sum(e["amount"] for e in entries if e["type"] == "credit")
    payments = sum(e["amount"] for e in entries if e["type"] == "payment")
    out = outstanding()
    biggest = max(out.items(), key=lambda kv: kv[1]) if out else (None, 0)
    return {
        "date": TODAY,
        "sales_total": sales, "credit_given": credit, "payments_received": payments,
        "outstanding_total": sum(out.values()),
        "biggest_outstanding_customer": biggest[0], "biggest_outstanding_amount": biggest[1],
        "entries_today": len(entries),
    }


def state():
    out = outstanding()
    return {
        "customers": [{"name": c["name"], "language": c["language"],
                       "outstanding": out.get(c["name"], 0)}
                      for c in store.all_customers()],
        "stock": store.all_stock(),
        "entries": list(reversed(store.all_entries())),
        "summary": summary(),
    }

# ------------------------------------------------------------------- parser
AMOUNT_RE = re.compile(r"(\d[\d,]*)\s*(?:rupees|rs\.?|inr|₹)", re.I)
FOR_AMOUNT_RE = re.compile(r"for\s+(\d[\d,]*)", re.I)


def find_amount(text):
    m = AMOUNT_RE.search(text) or FOR_AMOUNT_RE.search(text)
    return int(m.group(1).replace(",", "")) if m else None


def tidy_items(s):
    return re.sub(r"\s+", " ", s.strip(" .,")).strip()


def parse_utterance(text):
    """Parse one spoken/typed sentence into a structured entry.

    Returns a dict with a 'type' and either the extracted fields or
    needs_clarification=True when something important (usually the amount)
    is missing — the app must ask, never guess.
    """
    raw = text.strip()
    t = raw.lower()
    result = {"raw": raw, "type": None, "customer": None, "items": "", "amount": None,
              "qty": None, "item": "", "needs_clarification": False, "message": ""}

    # 3) "Received 500 rupees from Ramesh"
    m = re.search(r"received\s+(?:rs\.?\s*)?(\d[\d,]*)\s*(?:rupees\s+)?from\s+([a-z]+)", t)
    if m or t.startswith("received"):
        amt = int(m.group(1).replace(",", "")) if m else find_amount(t)
        name = m.group(2).title() if m else None
        result.update(type="payment", amount=amt, customer=name)
        if amt is None or not name:
            result.update(needs_clarification=True,
                          message="I heard a payment, but not the amount or the customer's name clearly. Please say it again, like: Received 500 rupees from Ramesh.")
        return finish(result)

    # 4) "Add 10 rice to stock" / "Add 5 kg sugar to stock"
    m = re.search(r"add\s+(?:(\d+)\s*(?:kg|litre|liter|packets?|pieces?|pcs)?\s+)?(.+?)\s+to\s+stock", t)
    if m:
        result.update(type="stock", qty=int(m.group(1)) if m.group(1) else 1,
                      item=tidy_items(m.group(2)))
        return finish(result)

    # 1) "Ramesh took rice and oil for 420 rupees on credit"
    m = re.search(r"^([a-z]+)\s+took\s+(.+?)(?:\s+for\s+(\d[\d,]*)\s*(?:rupees)?)?\s+on\s+credit", t)
    if m or "on credit" in t:
        if m:
            result.update(type="credit", customer=m.group(1).title(),
                          items=tidy_items(m.group(2)),
                          amount=int(m.group(3).replace(",", "")) if m.group(3) else find_amount(t))
        if result["amount"] is None:
            result.update(needs_clarification=True,
                          message="I heard a credit entry, but not the amount. How many rupees? Please say it again with the amount, like: Ramesh took rice for 420 rupees on credit.")
        if not result["customer"]:
            result.update(needs_clarification=True,
                          message="I heard a credit entry, but not who took it. Please say the customer's name first.")
        return finish(result)

    # 2) "Sold rice for 300 rupees" / "Sold 2 oil for 240 cash"
    m = re.search(r"sold\s+(?:(\d+)\s+)?(.+?)(?:\s+for\s+(\d[\d,]*)\s*(?:rupees|cash)?)?\s*(?:cash)?$", t)
    if t.startswith("sold") and m:
        result.update(type="sale", items=tidy_items(m.group(2)),
                      qty=int(m.group(1)) if m.group(1) else None,
                      amount=int(m.group(3).replace(",", "")) if m.group(3) else find_amount(t))
        if result["amount"] is None:
            result.update(needs_clarification=True,
                          message="I heard a sale, but not the amount. How many rupees was it for?")
        return finish(result)

    result.update(needs_clarification=True,
                  message="I could not understand that. Try one of these: 'Ramesh took rice and oil for 420 rupees on credit', 'Sold milk for 60 rupees', 'Received 500 rupees from Ramesh', or 'Add 10 rice to stock'.")
    return finish(result)


def finish(r):
    """Attach the spoken confirmation line the app reads out before saving."""
    if r["needs_clarification"]:
        r["spoken_confirmation"] = r["message"]
    elif r["type"] == "credit":
        r["spoken_confirmation"] = f"{r['customer']}, credit, {r['items']}, {r['amount']} rupees. Save it?"
    elif r["type"] == "sale":
        r["spoken_confirmation"] = f"Sold {r['items']} for {r['amount']} rupees, cash sale. Save it?"
    elif r["type"] == "payment":
        r["spoken_confirmation"] = f"Received {r['amount']} rupees from {r['customer']}. This reduces their credit balance. Save it?"
    elif r["type"] == "stock":
        r["spoken_confirmation"] = f"Add {r['qty']} {r['item']} to stock. Save it?"
    return r


REMINDERS = {
    "hi": "Namaste {name} ji, {shop} se bol rahe hain. Aapke khaate mein {amount} rupees baaki hain. Jab samay mile, kripya bhugtaan kar dein. Dhanyavaad!",
    "te": "Namaste {name} garu, {shop} nunchi matladutunnamu. Mee khaatalo {amount} rupees baaki unnayi. Veelu unnapudu dayachesi chllinchandi. Dhanyavaadalu!",
    "en": "Hello {name}, this is a friendly reminder from {shop}. Your current balance is {amount} rupees. Please pay whenever it is convenient. Thank you!",
}


def make_reminder(customer_name, shop="our shop"):
    cust = store.get_customer(customer_name)
    if not cust:
        # match on first name
        for c in store.all_customers():
            if c["name"].lower().startswith(customer_name.lower()):
                cust = c
                break
    if not cust:
        return {"error": "Unknown customer"}
    amt = outstanding().get(cust["name"], 0)
    msg = REMINDERS.get(cust["language"], REMINDERS["en"]).format(
        name=cust["name"].split()[0], amount=amt, shop=shop)
    return {"customer": cust["name"], "amount": amt, "language": cust["language"], "message": msg}


def match_customer(name):
    """Return the canonical customer name, creating the customer on confirm if new."""
    if not name:
        return None
    for c in store.all_customers():
        if c["name"].lower().startswith(name.lower()) or name.lower() in c["name"].lower():
            return c["name"]
    store.add_customer(name, "en")
    return name

# -------------------------------------------------------------------- http


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            data = (ROOT / "static" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/state":
            self.send_json(state())
        elif self.path == "/api/summary":
            self.send_json(summary())
        elif self.path == "/health":
            self.send_json({"status": "ok"})
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            body = self.read_json()
        except Exception:
            return self.send_json({"error": "bad json"}, 400)
        if self.path == "/api/parse":
            text = (body.get("text") or "").strip()
            if not text:
                return self.send_json({"needs_clarification": True,
                                       "message": "I did not hear anything. Please speak again, or type in the text box."})
            self.send_json(parse_utterance(text))
        elif self.path == "/api/entries":
            p = body
            if p.get("needs_clarification"):
                return self.send_json({"error": "entry needs clarification first"}, 400)
            customer = match_customer(p.get("customer"))
            e = add_entry(p.get("type"), customer=customer, items=p.get("items", ""),
                          amount=int(p.get("amount") or 0), qty=int(p.get("qty") or 0),
                          item=p.get("item", ""), raw=p.get("raw", ""))
            self.send_json({"saved": e, "summary": summary(), "state": state()})
        elif self.path == "/api/reminder":
            self.send_json(make_reminder(body.get("customer", "")))
        else:
            self.send_json({"error": "not found"}, 404)


if __name__ == "__main__":
    print(f"Storage: {store.describe()}", flush=True)
    print(f"Bharat Voice Sahayak running at http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
