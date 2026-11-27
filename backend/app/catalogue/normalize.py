"""Normalised identifiers used for duplicate detection."""

import re


def normalize_mpn(mpn: str) -> str:
    """'JKM-550M 72HL4/V' and 'jkm550m72hl4v' are the same part number."""
    return re.sub(r"[^A-Z0-9]", "", mpn.upper())


def normalize_name(name: str) -> str:
    """'Jinko  Solar Co., Ltd.' -> 'jinko solar co ltd'."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())
