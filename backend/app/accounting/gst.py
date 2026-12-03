"""GST arithmetic shared by invoices, bills and expenses.

Intra-state supplies (supplier's state = place of supply) carry CGST and SGST at half the rate
each; inter-state supplies carry IGST at the full rate. Tax is worked out per line and rounded to
the paisa; the document total is rounded to the rupee with a round-off line, as Indian invoices
usually are. Rates are the ones GST has used, including the 40% slab from 22 Sep 2025.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.api.errors import AppError

CENT = Decimal("0.01")
RUPEE = Decimal("1")
RATES = frozenset(
    Decimal(r)
    for r in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40")
)

# GST state codes; names in lower case so a customer's region can be matched.
STATE_CODES: dict[str, str] = {
    "jammu and kashmir": "01", "himachal pradesh": "02", "punjab": "03", "chandigarh": "04",
    "uttarakhand": "05", "haryana": "06", "delhi": "07", "rajasthan": "08", "uttar pradesh": "09",
    "bihar": "10", "sikkim": "11", "arunachal pradesh": "12", "nagaland": "13", "manipur": "14",
    "mizoram": "15", "tripura": "16", "meghalaya": "17", "assam": "18", "west bengal": "19",
    "jharkhand": "20", "odisha": "21", "chhattisgarh": "22", "madhya pradesh": "23",
    "gujarat": "24", "dadra and nagar haveli and daman and diu": "26", "maharashtra": "27",
    "karnataka": "29", "goa": "30", "lakshadweep": "31", "kerala": "32", "tamil nadu": "33",
    "puducherry": "34", "andaman and nicobar islands": "35", "telangana": "36",
    "andhra pradesh": "37", "ladakh": "38",
}  # fmt: skip
STATE_NAMES = {v: k.title().replace(" And ", " and ") for k, v in STATE_CODES.items()}


GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$")


def valid_gstin(g: str | None) -> str | None:
    """The GSTIN if it is well formed, else None (older records allowed looser values)."""
    if g is None:
        return None
    g = g.strip().upper()
    return g if GSTIN_RE.match(g) and g[:2] in STATE_NAMES else None


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def check_rate(rate: Decimal) -> Decimal:
    if rate.normalize() not in {r.normalize() for r in RATES}:
        raise AppError(422, "invalid_gst_rate", f"{rate}% is not a GST rate")
    return rate


def state_from(gstin: str | None, region: str | None) -> str | None:
    if valid_gstin(gstin):
        return gstin[:2]  # type: ignore[index]
    if region:
        r = region.strip().lower()
        if r in STATE_CODES:
            return STATE_CODES[r]
        if len(r) == 2 and r.isdigit() and r in STATE_NAMES:
            return r
    return None


def supply_type(our_state: str, place_of_supply: str) -> str:
    return "intra" if our_state == place_of_supply else "inter"


@dataclass(frozen=True)
class Tax:
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


def line_tax(taxable: Decimal, rate: Decimal, kind: str) -> Tax:
    taxable = money(taxable)
    if kind == "intra":
        half = money(taxable * rate / 200)
        return Tax(taxable, half, half, Decimal("0.00"))
    return Tax(taxable, Decimal("0.00"), Decimal("0.00"), money(taxable * rate / 100))


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    total: Decimal


def totals(taxes: Iterable[Tax], *, round_to_rupee: bool = True) -> Totals:
    ts = list(taxes)
    sub = sum((t.taxable for t in ts), Decimal("0.00"))
    c = sum((t.cgst for t in ts), Decimal("0.00"))
    s = sum((t.sgst for t in ts), Decimal("0.00"))
    i = sum((t.igst for t in ts), Decimal("0.00"))
    exact = sub + c + s + i
    total = exact.quantize(RUPEE, rounding=ROUND_HALF_UP) if round_to_rupee else exact
    total = money(total)
    return Totals(sub, c, s, i, money(total - exact), total)


_ONES = (
    "", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
)  # fmt: skip
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def _below_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")


def _below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " hundred")
    if r:
        parts.append(_below_100(r))
    return " ".join(parts)


def rupees_in_words(amount: Decimal) -> str:
    """Indian numbering: 1,25,000.50 -> 'One lakh twenty-five thousand rupees and fifty paise'."""
    amount = money(amount)
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    if rupees == 0:
        words = "zero"
    else:
        parts = []
        crore, rest = divmod(rupees, 10_000_000)
        lakh, rest = divmod(rest, 100_000)
        thousand, rest = divmod(rest, 1000)
        if crore:
            parts.append(_below_1000(crore) if crore < 1000 else str(crore))
            parts[-1] += " crore"
        if lakh:
            parts.append(_below_100(lakh) + " lakh")
        if thousand:
            parts.append(_below_100(thousand) + " thousand")
        if rest:
            parts.append(_below_1000(rest))
        words = " ".join(parts)
    out = f"{words} rupees"
    if paise:
        out += f" and {_below_100(paise)} paise"
    return out[0].upper() + out[1:] + " only"
