#!/usr/bin/env python3
"""Bharat Voice Sahayak — voice-first daily helper for small Indian shops.

Stdlib-only Python backend (no dependencies, no API keys).
Serves a single-page frontend and a small JSON API.
Run:  python3 app.py   (or: docker compose up)
"""
import json
import re
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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

stock = {name.lower(): {"name": name, "qty": qty} for name, qty in PRODUCTS}
customers = {c["name"].lower(): dict(c) for c in CUSTOMERS}
entries = []  # {id, date, type: sale|credit|payment|stock, customer, items, amount, qty, item, raw}


def add_entry(type_, customer=None, items="", amount=0, qty=0, item="", raw=""):
    e = {"id": len(entries) + 1, "date": TODAY, "type": type_, "customer": customer,
         "items": items, "amount": amount, "qty": qty, "item": item, "raw": raw}
    entries.append(e)
    if type_ == "stock" and item:
        key = item.lower()
        if key not in stock:
            stock[key] = {"name": item.title(), "qty": 0}
        stock[key]["qty"] += qty
    return e


def seed():
    if entries:
        return
    add_entry("sale", items="milk and bread", amount=95, raw="Sold milk and bread for 95 rupees")
    add_entry("credit", customer="Ramesh Kumar", items="rice and oil", amount=420,
              raw="Ramesh took rice and oil for 420 rupees on credit")
    add_entry("credit", customer="Kavitha Reddy", items="sugar and tea powder", amount=260,
              raw="Kavitha took sugar and tea powder for 260 rupees on credit")
    add_entry("sale", items="eggs", amount=84, raw="Sold eggs for 84 rupees")
    add_entry("payment", customer="Ramesh Kumar", amount=200,
              raw="Received 200 rupees from Ramesh")


seed()


def outstanding():
    out = {}
    for e in entries:
        if e["type"] == "credit" and e["customer"]:
            out[e["customer"]] = out.get(e["customer"], 0) + e["amount"]
        if e["type"] == "payment" and e["customer"]:
            out[e["customer"]] = out.get(e["customer"], 0) - e["amount"]
    return {k: v for k, v in out.items() if v != 0}


def summary():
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
    return {
        "customers": [{"name": c["name"], "language": c["language"],
                       "outstanding": outstanding().get(c["name"], 0)}
                      for c in customers.values()],
        "stock": sorted(stock.values(), key=lambda s: s["name"]),
        "entries": list(reversed(entries)),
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
    cust = customers.get(customer_name.lower())
    if not cust:
        # match on first name
        for c in customers.values():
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
    for c in customers.values():
        if c["name"].lower().startswith(name.lower()) or name.lower() in c["name"].lower():
            return c["name"]
    customers[name.lower()] = {"name": name, "language": "en"}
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
    print(f"Bharat Voice Sahayak running at http://localhost:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
