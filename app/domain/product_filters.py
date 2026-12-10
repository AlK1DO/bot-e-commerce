from dataclasses import dataclass
import math
from typing import Optional


@dataclass
class ProductFilters:
    categoria: Optional[str] = None
    marca: Optional[str] = None
    precio_min: Optional[float] = None
    precio_max: Optional[float] = None
    solo_stock: bool = False
    texto: Optional[str] = None


def parse_number(value: object, *, integer: bool = False) -> float | int | None:
    """Convierte precios o cantidades (ej. 'S/ 2,500') a float o int válido."""
    if value is None or isinstance(value, bool):
        return None
    try:
        cleaned = str(value).strip()
        if cleaned.lower().startswith("s/"):
            cleaned = cleaned[2:]
        cleaned = cleaned.replace(",", "").strip()
        number = float(cleaned)
        if not math.isfinite(number) or number < 0:
            return None
        if integer:
            return int(number) if number.is_integer() else None
        return number
    except (ValueError, TypeError):
        return None
