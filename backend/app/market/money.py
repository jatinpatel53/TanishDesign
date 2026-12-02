"""Marketplace amounts (ADR-0004). Pure functions; INR with paise precision.

The supplier sets its own price before GST. The company sees one price: supplier price plus the
platform margin (commission_bps, 300 = 3 %). Per line:

    goods   = quantity x supplier unit price            -> goes to the supplier
    gst     = goods x line GST rate                     -> goes to the supplier (it invoices goods)
    fee     = goods x commission                        -> the platform's margin
Per order:
    fee_gst = fee x GST on the platform's service (18 %)
    total   = goods + gst + fee + fee_gst               -> what the company pays
    tcs/tds = goods x GST TCS rate / income-tax TDS rate -> withheld, paid to the government
    payout  = goods + gst - tcs - tds                   -> transferred to the supplier

Every amount is rounded half-up to the paisa once, where it is first computed, and totals are
sums of rounded parts, so the database CHECKs (total and payout identities) always hold.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
BPS = Decimal(10000)


def r2(v: Decimal) -> Decimal:
    return v.quantize(PAISA, rounding=ROUND_HALF_UP)


def pct(amount: Decimal, bps: int) -> Decimal:
    return r2(amount * Decimal(bps) / BPS)


def buyer_unit_price(unit_price: Decimal, commission_bps: int) -> Decimal:
    """The one price a company sees per unit, before GST."""
    return r2(unit_price * (BPS + commission_bps) / BPS)


@dataclass(frozen=True)
class Rates:
    commission_bps: int
    fee_gst_bps: int
    gst_tcs_bps: int
    income_tax_tds_bps: int


@dataclass(frozen=True)
class LineIn:
    quantity: Decimal
    unit_price: Decimal  # supplier's, before GST
    gst_rate_bps: int


@dataclass(frozen=True)
class LineAmounts:
    goods_amount: Decimal
    goods_gst: Decimal
    fee_amount: Decimal

    @property
    def buyer_amount(self) -> Decimal:
        """The line as the company sees it, before GST."""
        return self.goods_amount + self.fee_amount


@dataclass(frozen=True)
class OrderAmounts:
    lines: list[LineAmounts]
    goods_amount: Decimal
    goods_gst: Decimal
    fee_amount: Decimal
    fee_gst: Decimal
    total_amount: Decimal
    tcs_amount: Decimal
    tds_amount: Decimal
    payout_amount: Decimal

    @property
    def buyer_subtotal(self) -> Decimal:
        return self.goods_amount + self.fee_amount

    @property
    def buyer_gst(self) -> Decimal:
        return self.goods_gst + self.fee_gst


def line_amounts(line: LineIn, rates: Rates) -> LineAmounts:
    goods = r2(line.quantity * line.unit_price)
    return LineAmounts(
        goods_amount=goods,
        goods_gst=pct(goods, line.gst_rate_bps),
        fee_amount=pct(goods, rates.commission_bps),
    )


def order_amounts(lines: list[LineIn], rates: Rates) -> OrderAmounts:
    parts = [line_amounts(x, rates) for x in lines]
    goods = sum((p.goods_amount for p in parts), Decimal("0.00"))
    gst = sum((p.goods_gst for p in parts), Decimal("0.00"))
    fee = sum((p.fee_amount for p in parts), Decimal("0.00"))
    fee_gst = pct(fee, rates.fee_gst_bps)
    tcs = pct(goods, rates.gst_tcs_bps)
    tds = pct(goods, rates.income_tax_tds_bps)
    return OrderAmounts(
        lines=parts,
        goods_amount=goods,
        goods_gst=gst,
        fee_amount=fee,
        fee_gst=fee_gst,
        total_amount=goods + gst + fee + fee_gst,
        tcs_amount=tcs,
        tds_amount=tds,
        payout_amount=goods + gst - tcs - tds,
    )
