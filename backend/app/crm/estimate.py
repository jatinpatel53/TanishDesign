"""A first-pass energy and savings estimate from a revision's assumptions, in exact decimals.

Rules of thumb, stated so a reviewer can check them:
- annual generation = capacity x specific yield x (1 - system losses)
- output falls by the degradation rate each year, over a 25-year life
- the tariff rises by the escalation rate each year
- payback is the year (interpolated) when cumulative savings reach the capex
- about 10 m2 of shade-free roof per kWp
"""

from decimal import ROUND_HALF_UP, Decimal

from app.crm.project_schemas import Assumptions, Estimate

LIFE_YEARS = 25
ROOF_M2_PER_KWP = Decimal(10)
_HUNDRED = Decimal(100)


def _q(d: Decimal, places: int) -> Decimal:
    return d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def estimate(a: Assumptions, monthly_consumption_kwh: Decimal | None) -> Estimate:
    cap = a.capacity_kwp
    if cap is None or a.specific_yield_kwh_per_kwp is None:
        return Estimate(
            annual_generation_kwh=None,
            monthly_generation_kwh=None,
            lifetime_generation_kwh=None,
            annual_savings=None,
            lifetime_savings=None,
            capex_total=None,
            simple_payback_years=None,
            inverter_ac_kw=None,
            roof_area_needed_m2=None,
            consumption_offset_pct=None,
        )
    losses = (a.system_losses_pct or Decimal(0)) / _HUNDRED
    annual = cap * a.specific_yield_kwh_per_kwp * (1 - losses)
    keep = 1 - (a.degradation_pct_per_year or Decimal(0)) / _HUNDRED
    rise = 1 + (a.tariff_escalation_pct or Decimal(0)) / _HUNDRED
    tariff = a.tariff_per_kwh
    capex = None if a.capex_per_kwp is None else cap * a.capex_per_kwp

    lifetime = Decimal(0)
    savings_total = Decimal(0)
    payback: Decimal | None = None
    for year in range(LIFE_YEARS):
        gen = annual * keep**year
        lifetime += gen
        if tariff is None:
            continue
        saved = gen * tariff * rise**year
        if capex is not None and payback is None and saved > 0 and savings_total + saved >= capex:
            payback = Decimal(year) + (capex - savings_total) / saved
        savings_total += saved

    offset = None
    if monthly_consumption_kwh:
        offset = _q(annual / (monthly_consumption_kwh * 12) * _HUNDRED, 0)
    return Estimate(
        annual_generation_kwh=_q(annual, 0),
        monthly_generation_kwh=_q(annual / 12, 0),
        lifetime_generation_kwh=_q(lifetime, 0),
        annual_savings=None if tariff is None else _q(annual * tariff, 0),
        lifetime_savings=None if tariff is None else _q(savings_total, 0),
        capex_total=None if capex is None else _q(capex, 0),
        simple_payback_years=None if payback is None else _q(payback, 1),
        inverter_ac_kw=_q(cap / a.dc_ac_ratio, 2) if a.dc_ac_ratio else None,
        roof_area_needed_m2=_q(cap * ROOF_M2_PER_KWP, 1),
        consumption_offset_pct=offset,
    )
