"""Pure code-normalization helpers shared by catalog, OFF mapper and scoring."""

from __future__ import annotations

import re


class InvalidBarcode(ValueError):
    pass


def normalize_barcode(value) -> str:
    """Normalize a barcode to EAN-13-like digits.

    Accepts EAN-8, UPC-A (12 -> padded to 13), EAN-13 and GTIN-14.
    Raises InvalidBarcode for empty/non-numeric/unsupported lengths.
    """
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 12:
        digits = "0" + digits
    if len(digits) not in (8, 13, 14):
        raise InvalidBarcode("Código de barras inválido.")
    return digits


def canonical_additive_code(value) -> str:
    """Normalize additive references to the Kume canonical `INS NNN` form.

    Accepts `INS 621`, `INS621`, `E621`, `e-621`, `en:e621`, `621`.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    raw = raw.split(":")[-1].strip().upper().replace(" ", "").replace("-", "")
    match = re.fullmatch(r"(?:INS|E)?(\d{2,4}[A-Z]?)", raw)
    if not match:
        return raw
    return f"INS {match.group(1)}"


def additive_tag_from_off(tag: str) -> str:
    return canonical_additive_code(tag)


def normalize_off_tag(tag: str) -> str:
    """`en:milk` -> `milk`, `en:tree-nuts` -> `tree-nuts`; empty when invalid."""
    raw = str(tag or "").strip().lower()
    if not raw:
        return ""
    if ":" in raw:
        raw = raw.split(":", 1)[1]
    raw = raw.replace("_", "-").strip()
    return raw
