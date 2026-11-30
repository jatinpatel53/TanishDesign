"""Ruleset register. A ruleset names its method, scope and review state; the engine refuses methods
that are not registered, and results always carry the ruleset id and version.

These rules check a design against the module's and inverter's own datasheet limits. They are not
a national standard and a result is never a certificate of compliance.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Ruleset:
    id: str
    version: str
    method: str
    title: str
    jurisdiction: str
    basis: str
    scope: tuple[str, ...]
    review_state: str  # "awaiting_review" until a qualified engineer signs off the golden vectors
    reviewer: str | None
    approved_on: str | None


GRID_TIED_STRINGS = Ruleset(
    id="TSDC-GT-STRING",
    version="1.0.0-draft",
    method="manufacturer_limits",
    title="Grid-tied PV string checks against manufacturer limits",
    jurisdiction="Not jurisdiction-specific: manufacturer datasheet limits only",
    basis=(
        "Linear temperature correction of module Voc, Vmp and Isc from STC (25 °C cell) using "
        "the datasheet temperature coefficients, compared with the inverter and module "
        "datasheet limits."
    ),
    scope=(
        "catalogue data completeness for the checks below",
        "maximum string Voc at the minimum cell temperature vs inverter max DC voltage",
        "maximum string Voc at the minimum cell temperature vs module max system voltage",
        "string Vmp at the maximum and minimum cell temperatures vs the inverter MPPT range",
        "parallel strings per MPPT vs the inverter limit, where the datasheet gives one",
        "MPPT short-circuit current at the maximum cell temperature vs the inverter limit",
        "MPPT operating current vs the inverter max input current",
    ),
    review_state="awaiting_review",
    reviewer=None,
    approved_on=None,
)

RULESETS: dict[str, Ruleset] = {GRID_TIED_STRINGS.method: GRID_TIED_STRINGS}
