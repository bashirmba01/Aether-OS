# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Receipt Scanner — "munshi ka register". Kharchon ka hisaab.

- :func:`scan_receipt` — receipt ki photo → vision se fields → expenses table
- :func:`add_expense` — manual entry
- :func:`expense_report` — din/hafta/maheena ka khulasa (Roman Urdu)
- :func:`export_expenses_csv` — Formal Accounts/khata app me import ke liye

Vision ``core/vision.py`` ka backend reuse hota hai (not configured → clean msg).
"""

from __future__ import annotations

import csv
import datetime
import json
import os
import re
import sqlite3

from core.config import get


def _db_path(config: dict) -> str:
    base = os.path.expanduser(get(config, "paths.data_dir", "~/.stonic") or "~/.stonic")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "mba-jinn.db")


def _table(config: dict) -> None:
    con = sqlite3.connect(_db_path(config))
    try:
        con.execute(
            "CREATE TABLE IF NOT EXISTS expenses("
            "id INTEGER PRIMARY KEY, date TEXT, vendor TEXT, amount REAL, "
            "currency TEXT DEFAULT 'PKR', items TEXT, note TEXT, "
            "source TEXT DEFAULT 'manual', created TEXT)")
        con.commit()
    finally:
        con.close()


def _today() -> str:
    return datetime.date.today().isoformat()


def add_expense(amount: float, vendor: str = "", note: str = "",
               date: str = "", currency: str = "PKR",
               config: dict | None = None) -> str:
    """Kharcha likho. Trigger: 'kharcha likho'."""
    config = config or {}
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return "Raqam samajh nahi ayi."
    if amount <= 0:
        return "Raqam 0 se zyada honi chahiye."
    date = (date or "").strip() or _today()
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        con.execute(
            "INSERT INTO expenses(date, vendor, amount, currency, note, source, created) "
            "VALUES(?,?,?,?,?,?,?)",
            (date, vendor.strip(), amount, currency, note.strip(), "manual",
             datetime.datetime.now().isoformat(timespec="seconds")),
        )
        con.commit()
    finally:
        con.close()
    v = f" — {vendor.strip()}" if vendor.strip() else ""
    return f"Kharcha likh liya ✅ — Rs {amount:,.0f}{v} ({date})"


def scan_receipt(image_path: str, config: dict | None = None) -> str:
    """Receipt ki photo scan karo → fields → expenses me save.

    Trigger: 'receipt scan karo'. Vision model par depend hai (honest limit).
    """
    config = config or {}
    image_path = os.path.expanduser((image_path or "").strip())
    if not image_path or not os.path.isfile(image_path):
        return "Receipt ki photo nahi mili. Sahi path do."
    try:
        from core import vision
    except Exception as exc:
        return f"Vision module load nahi hua: {exc}"
    try:
        with open(image_path, "rb") as fh:
            png = fh.read()
    except OSError as exc:
        return f"Photo parh nahi saka: {exc}"
    prompt = (
        "Ye ek kharch ki receipt hai. Sirf JSON jawab do, koi aur text nahi:\n"
        '{"vendor": "dukaan ka naam", "date": "YYYY-MM-DD", '
        '"amount": 1234.50, "currency": "PKR", "items": "cheezon ka khulasa"}\n'
        "Jo field na mile usay khaali string ya 0 rakho. Sirf valid JSON."
    )
    try:
        raw = vision._ask_vision(prompt, png, config, max_tokens=300)
    except Exception as exc:
        return f"Receipt parh nahi saka: {exc}"
    m = re.search(r"\{[^{}]*\}", raw, re.S)
    if not m:
        return "Receipt se kharcha samajh nahi aya — manual likh dun? ('kharcha likho')"
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return "Receipt ka jawab parse nahi hua — manual likh dun?"
    amount = data.get("amount") or 0
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        return ("Receipt me raqam nahi mili. Manual batao: "
                "'kharcha likho <raqam> <dukaan>'.")
    vendor = str(data.get("vendor") or "").strip()
    date = str(data.get("date") or "").strip() or _today()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        date = _today()
    items = str(data.get("items") or "").strip()
    currency = str(data.get("currency") or "PKR").strip() or "PKR"
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        con.execute(
            "INSERT INTO expenses(date, vendor, amount, currency, items, note, source, created) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (date, vendor, amount, currency, items, "receipt scan", "receipt",
             datetime.datetime.now().isoformat(timespec="seconds")),
        )
        con.commit()
    finally:
        con.close()
    return (f"Receipt scan ho gayi ✅ — {vendor or 'dukaan'}: "
            f"Rs {amount:,.0f} ({date})" + (f" — {items}" if items else ""))


def _period_range(period: str) -> tuple[str, str, str]:
    today = datetime.date.today()
    p = (period or "aaj").strip().lower()
    if p in ("hafta", "week"):
        start = today - datetime.timedelta(days=6)
        label = "pichhle 7 din"
    elif p in ("maheena", "month"):
        start = today.replace(day=1)
        label = "is maheene"
    else:
        start = today
        label = "aaj"
    return start.isoformat(), today.isoformat(), label


def expense_report(period: str = "aaj", config: dict | None = None) -> str:
    """Kharcha batao — din/hafta/maheena. Trigger: 'kharcha batao', 'aaj kitna kharcha hua'."""
    config = config or {}
    start, end, label = _period_range(period)
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        rows = con.execute(
            "SELECT date, vendor, amount, note FROM expenses "
            "WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC LIMIT 50",
            (start, end)).fetchall()
        total = con.execute(
            "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE date BETWEEN ? AND ?",
            (start, end)).fetchone()[0]
    finally:
        con.close()
    if not rows:
        return f"{label.capitalize()} ka koi kharcha darj nahi."
    lines = [f"Kharcha ({label}): kul Rs {total:,.0f}"]
    for d, v, a, n in rows[:10]:
        who = f" — {v}" if v else ""
        lines.append(f"  • {d}: Rs {a:,.0f}{who}")
    if len(rows) > 10:
        lines.append(f"  ... aur {len(rows)-10} entries")
    return "\n".join(lines)


def export_expenses_csv(path: str, config: dict | None = None) -> str:
    """CSV export — Formal Accounts/khata app me import ke liye.

    Format: date,vendor,amount,currency,items,note,source
    """
    config = config or {}
    path = os.path.expanduser((path or "").strip())
    if not path:
        return "Kahan export karun? Path do."
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        rows = con.execute(
            "SELECT date, vendor, amount, currency, items, note, source FROM expenses "
            "ORDER BY date, id").fetchall()
    finally:
        con.close()
    if not rows:
        return "Koi kharcha darj nahi — export khaali hoga."
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "vendor", "amount", "currency", "items", "note", "source"])
            w.writerows(rows)
    except OSError as exc:
        return f"Export nahi ho saka: {exc}"
    return (f"CSV export ho gaya ✅ — {len(rows)} entries → {path}\n"
            "Format: date,vendor,amount,currency,items,note,source "
            "(Formal Accounts me import kar sakte ho).")
