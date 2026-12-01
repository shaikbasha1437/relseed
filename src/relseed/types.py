"""Field value generators. All personal values are invented, never copied."""

from __future__ import annotations

import string
import uuid as uuidlib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from relseed import catalog
from relseed.errors import RelSeedError
from relseed.schema import Field

# Documentation / test ranges (RFC 5737).
TEST_NETS = (
    ("192.0.2.", 0, 255),
    ("198.51.100.", 0, 255),
    ("203.0.113.", 0, 255),
)

# 555 is not an assigned NANP area code. Combined with a 01X exchange this
# stays in "555-01xx style" and yields 10_000 distinct numbers.
PHONE_AREA = "555"


@dataclass
class DrawContext:
    """Per-row context passed to a generator."""

    rng: Any
    row_index: int
    field: Field
    parents: dict[str, list[dict[str, Any]]]
    row: dict[str, Any] | None = None


def generate_value(ctx: DrawContext) -> Any:
    try:
        fn = GENERATORS[ctx.field.type]
    except KeyError as exc:
        raise RelSeedError(f"unsupported type {ctx.field.type!r}") from exc
    return fn(ctx)


def gen_id(ctx: DrawContext) -> int:
    fld = ctx.field
    return fld.start + ctx.row_index * fld.step


def gen_uuid(ctx: DrawContext) -> str:
    raw = bytes(ctx.rng.getrandbits(8) for _ in range(16))
    data = bytearray(raw)
    data[6] = (data[6] & 0x0F) | 0x40  # version 4
    data[8] = (data[8] & 0x3F) | 0x80  # RFC 4122 variant
    return str(uuidlib.UUID(bytes=bytes(data)))


def gen_bool(ctx: DrawContext) -> bool:
    return ctx.rng.random() < ctx.field.p_true


def _as_int(value: Any, default: int) -> int:
    if value is None:
        return default
    return int(value)


def gen_int(ctx: DrawContext) -> int:
    lo = _as_int(ctx.field.min, 0)
    hi = _as_int(ctx.field.max, 100)
    if lo > hi:
        raise RelSeedError(f"field {ctx.field.name} min ({lo}) is greater than max ({hi})")
    return ctx.rng.randint(lo, hi)


def _as_float(value: Any, default: float) -> float:
    if value is None:
        return default
    return float(value)


def gen_float(ctx: DrawContext) -> float:
    lo = _as_float(ctx.field.min, 0.0)
    hi = _as_float(ctx.field.max, 1.0)
    if lo > hi:
        raise RelSeedError(f"field {ctx.field.name} min ({lo}) is greater than max ({hi})")
    if lo == hi:
        number = lo
    else:
        number = ctx.rng.uniform(lo, hi)
    precision = ctx.field.precision
    if precision is not None:
        return round(number, precision)
    return number


def gen_decimal(ctx: DrawContext) -> Decimal:
    precision = ctx.field.precision if ctx.field.precision is not None else 2
    lo = Decimal(str(ctx.field.min if ctx.field.min is not None else 0))
    hi = Decimal(str(ctx.field.max if ctx.field.max is not None else 1000))
    if lo > hi:
        raise RelSeedError(f"field {ctx.field.name} min ({lo}) is greater than max ({hi})")
    quant = Decimal("1").scaleb(-precision)
    if lo == hi:
        return lo.quantize(quant, rounding=ROUND_HALF_EVEN)
    span = hi - lo
    number = lo + span * Decimal(str(ctx.rng.random()))
    if number > hi:
        number = hi
    return number.quantize(quant, rounding=ROUND_HALF_EVEN)


def gen_enum(ctx: DrawContext) -> Any:
    values = ctx.field.values or []
    if not values:
        raise RelSeedError(f"field {ctx.field.name} enum has no values")
    weights = ctx.field.weights
    if weights:
        return ctx.rng.choices(values, weights=weights, k=1)[0]
    return values[ctx.rng.randrange(len(values))]


def _pick(ctx: DrawContext, seq: tuple[str, ...] | list[str]) -> str:
    return seq[ctx.rng.randrange(len(seq))]


def gen_first_name(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.FIRST_NAMES)


def gen_last_name(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.LAST_NAMES)


def gen_name(ctx: DrawContext) -> str:
    return f"{gen_first_name(ctx)} {gen_last_name(ctx)}"


def _slug(value: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "." if ch.isspace() else "" for ch in value)


def gen_email(ctx: DrawContext) -> str:
    first, last = _name_parts_from_row(ctx)
    if not first:
        first = _slug(gen_first_name(ctx)).replace(".", "")
    if not last:
        last = _slug(gen_last_name(ctx)).replace(".", "")
    domain = _pick(ctx, catalog.EMAIL_DOMAINS)
    # A short numeric tag keeps collisions rare without looking like a real mailbox.
    tag = ctx.rng.randint(1, 9999)
    return f"{first}.{last}{tag}@{domain}"


def _name_parts_from_row(ctx: DrawContext) -> tuple[str, str]:
    row = ctx.row or {}
    first = _slug(str(row.get("first_name") or "")).replace(".", "")
    last = _slug(str(row.get("last_name") or "")).replace(".", "")
    if first or last:
        return first, last
    full = row.get("name")
    if isinstance(full, str) and full.strip():
        parts = full.split()
        if len(parts) >= 2:
            return _slug(parts[0]).replace(".", ""), _slug(parts[-1]).replace(".", "")
        return _slug(parts[0]).replace(".", ""), ""
    return "", ""


def gen_phone(ctx: DrawContext) -> str:
    """Return a 555-01xx style number in the unassigned 555 area code.

    The exchange is 010-019 and the station is 0000-9999, which gives 10,000
    distinct values, all visibly fictional.
    """
    exchange = 10 + ctx.rng.randint(0, 9)
    station = ctx.rng.randint(0, 9999)
    fmt = (ctx.field.format or "e164").lower()
    if fmt in {"national", "paren", "us"}:
        return f"({PHONE_AREA}) {exchange:03d}-{station:04d}"
    if fmt in {"dash", "hyphen"}:
        return f"{PHONE_AREA}-{exchange:03d}-{station:04d}"
    if fmt in {"digits", "plain"}:
        return f"{PHONE_AREA}{exchange:03d}{station:04d}"
    return f"+1-{PHONE_AREA}-{exchange:03d}-{station:04d}"


def _parse_date(value: Any, default: date) -> date:
    if value is None:
        return default
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise RelSeedError(f"invalid date {value!r}; use YYYY-MM-DD") from exc


def _parse_datetime(value: Any, default: datetime) -> datetime:
    if value is None:
        return default
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value).replace("Z", "+00:00")
    try:
        if "T" in text or " " in text:
            return datetime.fromisoformat(text.replace(" ", "T"))
        return datetime.combine(date.fromisoformat(text[:10]), time.min)
    except ValueError as exc:
        raise RelSeedError(f"invalid datetime {value!r}; use ISO 8601") from exc


def gen_date(ctx: DrawContext) -> str:
    lo = _parse_date(ctx.field.min, date(2020, 1, 1))
    hi = _parse_date(ctx.field.max, date(2026, 12, 31))
    if lo > hi:
        raise RelSeedError(f"field {ctx.field.name} min date is after max date")
    span = (hi - lo).days
    chosen = lo + timedelta(days=ctx.rng.randint(0, span))
    fmt = ctx.field.format or "%Y-%m-%d"
    return chosen.strftime(fmt)


def gen_datetime(ctx: DrawContext) -> str:
    lo = _parse_datetime(ctx.field.min, datetime(2020, 1, 1))
    hi = _parse_datetime(ctx.field.max, datetime(2026, 12, 31, 23, 59, 59))
    if lo > hi:
        raise RelSeedError(f"field {ctx.field.name} min datetime is after max datetime")
    span = int((hi - lo).total_seconds())
    chosen = lo + timedelta(seconds=ctx.rng.randint(0, max(span, 0)))
    fmt = ctx.field.format
    if fmt:
        return chosen.strftime(fmt)
    return chosen.replace(microsecond=0).isoformat(sep=" ")


def gen_string(ctx: DrawContext) -> str:
    lo = ctx.field.min_length if ctx.field.min_length is not None else 6
    hi = ctx.field.max_length if ctx.field.max_length is not None else max(lo, 16)
    length = ctx.rng.randint(lo, hi)
    parts: list[str] = []
    while sum(len(p) + 1 for p in parts) < length:
        parts.append(_pick(ctx, catalog.WORDS))
    text = " ".join(parts).strip()
    if len(text) < length:
        # Pad with a trailing invented syllable rather than repeating source text.
        text = (text + " " + _pick(ctx, catalog.WORDS)).strip()
    return text[:length].rstrip()


def gen_text(ctx: DrawContext) -> str:
    # A slightly longer default than `string`.
    if ctx.field.min_length is None and ctx.field.max_length is None:
        shadow = Field(
            name=ctx.field.name,
            type="text",
            min_length=24,
            max_length=72,
        )
        return gen_string(DrawContext(ctx.rng, ctx.row_index, shadow, ctx.parents))
    return gen_string(ctx)


def gen_company(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.COMPANIES)


def gen_street(ctx: DrawContext) -> str:
    number = ctx.rng.randint(10, 9999)
    stem = _pick(ctx, catalog.STREET_STEMS)
    suffix = _pick(ctx, catalog.STREET_SUFFIXES)
    return f"{number} {stem} {suffix}"


def gen_city(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.CITIES)


def gen_state(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.STATES)


def gen_state_abbr(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.STATE_ABBR)


def gen_country(ctx: DrawContext) -> str:
    return _pick(ctx, catalog.COUNTRIES)


def gen_zip(ctx: DrawContext) -> str:
    """Unused 00001-00499 range (USPS ZIPs start at 00501)."""
    return f"{ctx.rng.randint(1, 499):05d}"


def gen_address(ctx: DrawContext) -> str:
    return f"{gen_street(ctx)}, {gen_city(ctx)}, {gen_state_abbr(ctx)} {gen_zip(ctx)}"


def gen_url(ctx: DrawContext) -> str:
    domain = _pick(ctx, catalog.EMAIL_DOMAINS)
    path = _pick(ctx, catalog.WORDS)
    n = ctx.rng.randint(1, 999)
    return f"https://{domain}/{path}/{n}"


def gen_ipv4(ctx: DrawContext) -> str:
    prefix, lo, hi = TEST_NETS[ctx.rng.randrange(len(TEST_NETS))]
    return f"{prefix}{ctx.rng.randint(lo, hi)}"


def gen_const(ctx: DrawContext) -> Any:
    return ctx.field.value


def gen_fk(ctx: DrawContext) -> Any:
    table = ctx.field.table or ""
    column = ctx.field.field or ""
    rows = ctx.parents.get(table)
    if not rows:
        raise RelSeedError(
            f"cannot fill foreign key {ctx.field.name}: parent table {table!r} is empty"
        )
    candidates = [row[column] for row in rows if row.get(column) is not None]
    if not candidates:
        raise RelSeedError(
            f"cannot fill foreign key {ctx.field.name}: {table}.{column} has no non-null values"
        )
    return candidates[ctx.rng.randrange(len(candidates))]


GENERATORS = {
    "id": gen_id,
    "uuid": gen_uuid,
    "bool": gen_bool,
    "int": gen_int,
    "float": gen_float,
    "decimal": gen_decimal,
    "enum": gen_enum,
    "name": gen_name,
    "first_name": gen_first_name,
    "last_name": gen_last_name,
    "email": gen_email,
    "phone": gen_phone,
    "date": gen_date,
    "datetime": gen_datetime,
    "string": gen_string,
    "text": gen_text,
    "company": gen_company,
    "street": gen_street,
    "city": gen_city,
    "state": gen_state,
    "state_abbr": gen_state_abbr,
    "country": gen_country,
    "zip": gen_zip,
    "address": gen_address,
    "url": gen_url,
    "ipv4": gen_ipv4,
    "const": gen_const,
    "fk": gen_fk,
}

# Letters used if a unique retry needs a suffix.
_ALPHANUM = string.ascii_lowercase + string.digits
