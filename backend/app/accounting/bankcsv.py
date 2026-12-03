"""Reading bank statements exported as CSV (Phase 9.6b). No web or database code here.

Indian banks' CSV exports differ: a few lines about the account before the table, then columns
such as Date / Txn Date / Value Date, Narration / Description / Particulars, Chq./Ref.No.,
Withdrawal Amt. / Debit, Deposit Amt. / Credit (or one signed Amount with a Dr/Cr column), and
Closing Balance. The header row is found by its column names; rows that are not transactions
(blank, totals, footers) are reported, not guessed at.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

MAX_ROWS = 5000
HEADER_SCAN = 40

DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%d.%m.%Y",
    "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d %b %y", "%d/%b/%Y",
)  # fmt: skip

ROLES: dict[str, tuple[str, ...]] = {
    "date": ("txn date", "transaction date", "tran date", "date", "value date", "posting date"),
    "description": ("narration", "description", "particulars", "remarks", "details"),
    "reference": ("chq ref no", "chq no", "cheque no", "ref no", "reference", "ref", "utr"),
    "withdrawal": ("withdrawal amt", "withdrawal", "withdrawals", "debit amount", "debit", "dr"),
    "deposit": ("deposit amt", "deposit", "deposits", "credit amount", "credit", "cr"),
    "amount": ("amount", "transaction amount", "txn amount"),
    "drcr": ("dr cr", "cr dr", "type", "debit credit"),
    "balance": ("closing balance", "balance", "running balance", "available balance"),
}


@dataclass(frozen=True)
class Row:
    line: int
    txn_date: date
    description: str
    reference: str | None
    amount: Decimal  # deposits positive, withdrawals negative
    balance: Decimal | None
    fingerprint: str


@dataclass
class Parsed:
    rows: list[Row]
    errors: list[tuple[int, str]]


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z]+", " ", h.lower())).strip()


def _columns(header: list[str]) -> dict[str, int]:
    names = [_norm(h) for h in header]
    found: dict[str, int] = {}
    for role, options in ROLES.items():
        for opt in options:  # earlier options win, e.g. txn date over value date
            hit = next(
                (i for i, n in enumerate(names) if n == opt and i not in found.values()), None
            )
            if hit is None:
                hit = next(
                    (
                        i
                        for i, n in enumerate(names)
                        if len(opt) > 3 and opt in n and i not in found.values()
                    ),
                    None,
                )
            if hit is not None:
                found[role] = hit
                break
    return found


def _usable(cols: dict[str, int]) -> bool:
    return "date" in cols and (("withdrawal" in cols and "deposit" in cols) or "amount" in cols)


def parse_date(s: str) -> date | None:
    s = s.strip()
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()  # noqa: DTZ007 - a calendar date, no time
        except ValueError:
            continue
    return None


def parse_amount(s: str) -> Decimal | None:
    """'1,23,456.70', '(500.00)', '500.00 Dr', '₹ 1,000' -> Decimal; '' or '-' -> None."""
    t = s.strip().replace(",", "").replace("₹", "").replace("INR", "").strip()
    if t in ("", "-", "--"):
        return None
    sign = 1
    low = t.lower()
    if low.endswith("dr"):
        sign, t = -1, t[:-2].strip()
    elif low.endswith("cr"):
        t = t[:-2].strip()
    if t.startswith("(") and t.endswith(")"):
        sign, t = -sign, t[1:-1]
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None
    return (v * sign).quantize(Decimal("0.01"))


def parse(text: str) -> Parsed:
    reader = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    head_at, cols = None, {}
    for i, r in enumerate(reader[:HEADER_SCAN]):
        c = _columns(r)
        if _usable(c):
            head_at, cols = i, c
            break
    if head_at is None:
        return Parsed(
            [],
            [(0, "Could not find the header row: it needs a date column and withdrawal and "
                 "deposit (or amount) columns")],
        )  # fmt: skip
    rows: list[Row] = []
    errors: list[tuple[int, str]] = []
    seen: dict[str, int] = {}

    def cell(r: list[str], role: str) -> str:
        i = cols.get(role)
        return r[i].strip() if i is not None and i < len(r) else ""

    for n, r in enumerate(reader[head_at + 1 :], start=head_at + 2):
        if not any(x.strip() for x in r):
            continue
        if len(rows) >= MAX_ROWS:
            errors.append((n, f"Only the first {MAX_ROWS} transactions are read"))
            break
        d = parse_date(cell(r, "date"))
        if d is None:
            errors.append((n, "Not a transaction: no date"))
            continue
        if "amount" in cols and not ("withdrawal" in cols and "deposit" in cols):
            amt = parse_amount(cell(r, "amount"))
            flag = cell(r, "drcr").lower()
            if amt is not None and flag.startswith("d"):
                amt = -abs(amt)
            elif amt is not None and flag.startswith("c"):
                amt = abs(amt)
        else:
            w, dep = parse_amount(cell(r, "withdrawal")), parse_amount(cell(r, "deposit"))
            if w and dep:
                errors.append((n, "Both a withdrawal and a deposit"))
                continue
            amt = -abs(w) if w else (abs(dep) if dep else None)
        if not amt:
            errors.append((n, "No amount"))
            continue
        desc = re.sub(r"\s+", " ", cell(r, "description"))[:500] or "(no description)"
        ref = cell(r, "reference")[:100] or None
        bal = parse_amount(cell(r, "balance"))
        key = f"{d.isoformat()}|{amt}|{desc}|{ref or ''}|{bal if bal is not None else ''}"
        k = seen.get(key, 0)
        seen[key] = k + 1
        fp = hashlib.sha256(f"{key}|{k}".encode()).hexdigest()
        rows.append(Row(n, d, desc, ref, amt, bal, fp))
    return Parsed(rows, errors)
