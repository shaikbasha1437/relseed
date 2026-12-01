"""Infer a relseed schema from CSV files without copying personal values."""

from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from relseed.errors import RelSeedError
from relseed.schema import Field, Schema, Table, dump_schema, is_ident

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# 7-15 digits after stripping common punctuation, or a leading +
PHONE_RE = re.compile(
    r"^\+?"
    r"(?:[\s().-]?\d){7,15}$"
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_DT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$"
)
IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
URL_RE = re.compile(r"^https?://", re.I)
BOOL_TRUE = {"true", "t", "yes", "y", "1"}
BOOL_FALSE = {"false", "f", "no", "n", "0"}
PII_TYPES = frozenset(
    {
        "name",
        "first_name",
        "last_name",
        "email",
        "phone",
        "street",
        "address",
        "zip",
        "url",
        "ipv4",
        "company",
        "text",
        "string",
    }
)
# Columns whose values may be copied into an enum (short categorical tokens).
ENUM_NAME_HINTS = re.compile(
    r"(status|state|type|flag|code|category|level|grade|plan|role|"
    r"currency|country|gender|weekday|month|method|channel|source|"
    r"tier|kind|mode|reason|result|priority|stage|region)$",
    re.I,
)
ENUM_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-./ ]{0,39}$")
SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class ColumnStats:
    name: str
    values: list[str]
    nulls: int
    total: int


def profile_path(
    path: str | Path,
    rows: int | None = None,
    seed: int = 42,
) -> Schema:
    """Profile a CSV file or a directory of CSV files and return a schema."""
    path = Path(path)
    if not path.exists():
        raise RelSeedError(f"path not found: {path}")
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.suffix.lower() == ".csv" and p.is_file())
        if not files:
            raise RelSeedError(f"no CSV files in {path}")
        tables = [_profile_csv_file(f, rows=rows) for f in files]
        schema = Schema(tables=tables, seed=seed, version=1)
        _infer_foreign_keys(schema)
        return schema
    if path.suffix.lower() != ".csv":
        raise RelSeedError(f"expected a .csv file or a directory of CSVs, got {path}")
    return Schema(tables=[_profile_csv_file(path, rows=rows)], seed=seed, version=1)


def profile_csv(
    path: str | Path,
    table: str | None = None,
    rows: int | None = None,
    seed: int = 42,
) -> Schema:
    """Profile a single CSV file."""
    table_obj = _profile_csv_file(Path(path), table=table, rows=rows)
    return Schema(tables=[table_obj], seed=seed, version=1)


def write_profile(schema: Schema, dest: str | Path) -> Path:
    dest = Path(dest)
    dump_schema(schema, dest)
    return dest


def _profile_csv_file(path: Path, table: str | None = None, rows: int | None = None) -> Table:
    name = table or _table_name(path)
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise RelSeedError(f"{path} has no header row")
        raw_names = [n if n is not None else "" for n in reader.fieldnames]
        columns = _unique_column_names(raw_names)
        buckets: dict[str, list[str | None]] = {col: [] for col in columns}
        count = 0
        for raw in reader:
            count += 1
            for original, col in zip(raw_names, columns):
                value = raw.get(original, "")
                buckets[col].append(_blank_to_none(value))
    if rows is None:
        rows = count
    fields = [_infer_field(col, buckets[col]) for col in columns]
    return Table(name=name, fields=fields, rows=max(rows, 0))


def _blank_to_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text.lower() in {"null", "none", "na", "n/a"}:
        return None
    return text


def _table_name(path: Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", path.stem).strip("_")
    if not stem:
        stem = "table"
    if stem[0].isdigit():
        stem = "t_" + stem
    return stem


def _unique_column_names(names: list[str]) -> list[str]:
    used: dict[str, int] = {}
    out: list[str] = []
    for raw in names:
        base = re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip() or "column").strip("_") or "column"
        if base[0].isdigit():
            base = "c_" + base
        if not is_ident(base):
            base = "column"
        n = used.get(base, 0)
        used[base] = n + 1
        out.append(base if n == 0 else f"{base}_{n + 1}")
    return out


def _infer_field(name: str, values: list[str | None]) -> Field:
    total = len(values)
    present = [v for v in values if v is not None]
    nulls = total - len(present)
    nullable = (nulls / total) if total else 0.0
    unique = bool(present) and len(set(present)) == len(present)
    name_l = name.lower()

    if not present:
        return Field(name=name, type="string", nullable=1.0, min_length=4, max_length=16)

    kind = _detect_type(name_l, present)

    if kind == "id":
        start = 1
        ints = [_try_int(v) for v in present]
        if all(x is not None for x in ints) and ints:
            start = min(ints)  # type: ignore[type-var]
        return Field(name=name, type="id", start=int(start or 1), unique=True)

    if kind == "bool":
        trues = sum(1 for v in present if v.strip().lower() in BOOL_TRUE)
        p_true = trues / len(present)
        return Field(
            name=name,
            type="bool",
            nullable=_round_rate(nullable),
            p_true=_round_rate(p_true),
        )

    if kind in {"int", "float"}:
        numbers = [_try_float(v) for v in present]
        numbers_f = [n for n in numbers if n is not None]
        lo, hi = min(numbers_f), max(numbers_f)
        if kind == "int":
            return Field(
                name=name,
                type="int",
                min=int(lo),
                max=int(hi),
                unique=unique,
                nullable=_round_rate(nullable),
            )
        precision = _float_precision(present)
        return Field(
            name=name,
            type="decimal" if precision is not None and precision <= 6 else "float",
            min=_num(lo, precision),
            max=_num(hi, precision),
            precision=precision,
            unique=unique,
            nullable=_round_rate(nullable),
        )

    if kind in {"date", "datetime"}:
        dates = [_try_datetime(v) for v in present]
        dates_f = [d for d in dates if d is not None]
        lo, hi = min(dates_f), max(dates_f)
        if kind == "date":
            return Field(
                name=name,
                type="date",
                min=lo.date().isoformat() if isinstance(lo, datetime) else lo.isoformat(),
                max=hi.date().isoformat() if isinstance(hi, datetime) else hi.isoformat(),
                nullable=_round_rate(nullable),
                unique=unique,
            )
        return Field(
            name=name,
            type="datetime",
            min=lo.replace(microsecond=0).isoformat(sep=" "),
            max=hi.replace(microsecond=0).isoformat(sep=" "),
            nullable=_round_rate(nullable),
            unique=unique,
        )

    # Enumerations copy short categorical tokens only, never PII-looking values.
    # Do not override a more specific detected type such as country or city.
    if kind == "enum" or (kind in {"string", "text"} and _looks_like_enum(name_l, present, kind)):
        tokens = _safe_enum_values(present)
        if tokens:
            weights = _enum_weights(present, tokens)
            return Field(
                name=name,
                type="enum",
                values=tokens,
                weights=weights,
                nullable=_round_rate(nullable),
                unique=False,
            )
        # If the values were not safe to copy, fall through to a typed generator.
        if kind == "enum":
            kind = "string"

    if kind in PII_TYPES or kind in {
        "email",
        "phone",
        "name",
        "first_name",
        "last_name",
        "company",
        "city",
        "state",
        "state_abbr",
        "country",
        "street",
        "address",
        "zip",
        "url",
        "ipv4",
    }:
        fld = Field(
            name=name,
            type=kind,
            unique=unique,
            nullable=_round_rate(nullable),
        )
        if kind in {"string", "text"}:
            lengths = [len(v) for v in present]
            fld.min_length = max(1, min(lengths))
            fld.max_length = max(max(lengths), fld.min_length)
        return fld

    lengths = [len(v) for v in present]
    return Field(
        name=name,
        type="string",
        min_length=max(1, min(lengths)),
        max_length=max(max(lengths), 1),
        unique=unique,
        nullable=_round_rate(nullable),
    )


def _detect_type(name: str, present: list[str]) -> str:
    # Name-based hints first for PII-ish columns, so we do not treat a column
    # of emails as an enum of the source addresses.
    if _name_is(name, ("email", "e_mail", "mail", "email_address")):
        return "email"
    if _name_is(name, ("phone", "mobile", "tel", "telephone", "cell")):
        return "phone"
    if _name_is(name, ("first_name", "firstname", "given_name", "givenname")):
        return "first_name"
    if _name_is(name, ("last_name", "lastname", "surname", "family_name")):
        return "last_name"
    name_hints = {"name", "full_name", "fullname", "customer_name", "user_name", "person"}
    if name in name_hints or name.endswith("_name"):
        return "name"
    if _name_is(name, ("company", "company_name", "employer", "organization", "org")):
        return "company"
    if _name_is(name, ("city", "town")):
        return "city"
    if name in {"state_abbr", "state_code"} or name.endswith("_state_abbr"):
        return "state_abbr"
    if name in {"state", "province"}:
        return "state"
    if _name_is(name, ("country", "country_name")):
        return "country"
    if _name_is(name, ("zip", "zipcode", "zip_code", "postal", "postal_code", "postcode")):
        return "zip"
    if _name_is(name, ("ip", "ipv4", "ip_address", "ipaddress")):
        return "ipv4"
    if _name_is(name, ("url", "website", "homepage", "link")):
        return "url"
    if (
        name in {"address", "addr", "street_address", "mailing_address"}
        or name.endswith("_street_address")
        or name.endswith("_mailing_address")
    ):
        return "address"
    if _name_is(name, ("street", "street_name")):
        return "street"

    if name == "id" or (name.endswith("_id") and _all_int(present) and _is_unique(present)):
        return "id"
    if name == "uuid" or name.endswith("_uuid"):
        return "uuid"

    if _all_bool(present, name):
        return "bool"
    if _all_int(present):
        return "int"
    if _all_float(present):
        return "float"
    if all(ISO_DATE_RE.match(v) and _ok_date(v) for v in present):
        return "date"
    if all((ISO_DT_RE.match(v) or ISO_DATE_RE.match(v)) and _ok_datetime(v) for v in present):
        return "datetime"
    if all(EMAIL_RE.match(v) for v in present):
        return "email"
    if all(_looks_phone(v) for v in present):
        return "phone"
    if all(URL_RE.match(v) for v in present):
        return "url"
    if all(IPV4_RE.match(v) for v in present):
        return "ipv4"
    if _looks_like_enum(name, present, "string"):
        return "enum"
    # Long free text vs short strings.
    avg_len = sum(len(v) for v in present) / len(present)
    if avg_len >= 40:
        return "text"
    return "string"


def _name_is(name: str, options: Iterable[str]) -> bool:
    return name in options or any(name.endswith("_" + opt) for opt in options)


BOOL_NAME_HINTS = re.compile(
    r"(active|enabled|disabled|flag|bool|boolean|ok|yes|is_[a-z]|has_[a-z]|can_[a-z])",
    re.I,
)
WORD_BOOL = frozenset({"true", "t", "yes", "y", "false", "f", "no", "n"})
DIGIT_BOOL = frozenset({"0", "1"})


def _all_bool(values: list[str], name: str = "") -> bool:
    lowered = [v.strip().lower() for v in values]
    if all(v in WORD_BOOL for v in lowered):
        return True
    if all(v in DIGIT_BOOL or v in WORD_BOOL for v in lowered) and BOOL_NAME_HINTS.search(name):
        return True
    return False


def _all_int(values: list[str]) -> bool:
    return all(_try_int(v) is not None for v in values)


def _all_float(values: list[str]) -> bool:
    return all(_try_float(v) is not None for v in values)


def _looks_bool_token(value: str) -> bool:
    return value.strip().lower() in BOOL_TRUE or value.strip().lower() in BOOL_FALSE


def _try_int(value: str) -> int | None:
    text = value.strip()
    if re.fullmatch(r"[+-]?\d+", text):
        try:
            return int(text)
        except ValueError:
            return None
    return None


def _try_float(value: str) -> float | None:
    text = value.strip().replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _try_datetime(value: str) -> datetime | date | None:
    text = value.strip()
    try:
        if ISO_DT_RE.match(text):
            return datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T"))
        if ISO_DATE_RE.match(text):
            return date.fromisoformat(text[:10])
    except ValueError:
        return None
    return None


def _ok_date(value: str) -> bool:
    try:
        date.fromisoformat(value[:10])
        return True
    except ValueError:
        return False


def _ok_datetime(value: str) -> bool:
    return _try_datetime(value) is not None


def _looks_phone(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15:
        return False
    return bool(PHONE_RE.match(value.strip()))


def _is_unique(values: list[str]) -> bool:
    return len(set(values)) == len(values)


def _looks_like_enum(name: str, present: list[str], kind: str) -> bool:
    if kind in PII_TYPES and kind not in {"string", "text"}:
        return False
    unique = list(dict.fromkeys(present))
    if not unique:
        return False
    n = len(present)
    if len(unique) > 20:
        return False
    if len(unique) > 1 and len(unique) / n > 0.2 and n > 30:
        return False
    if not all(ENUM_TOKEN_RE.match(v) for v in unique):
        return False
    if any(EMAIL_RE.match(v) or _looks_phone(v) for v in unique):
        return False
    # Names-as-enums: two or more capitalized words look like people.
    if any(_looks_person_name(v) for v in unique):
        return False
    hinted = bool(ENUM_NAME_HINTS.search(name))
    if hinted:
        return True
    # Short, repeated tokens are still treated as categories.
    return len(unique) <= 12 and all(len(v) <= 24 for v in unique)


def _looks_person_name(value: str) -> bool:
    parts = value.split()
    if len(parts) < 2:
        return False
    return all(p[0].isupper() and p[1:].islower() for p in parts if p.isalpha() and len(p) > 1)


def _safe_enum_values(present: list[str]) -> list[str]:
    unique = list(dict.fromkeys(present))
    if any(not ENUM_TOKEN_RE.match(v) for v in unique):
        return []
    if any(EMAIL_RE.match(v) or _looks_phone(v) or _looks_person_name(v) for v in unique):
        return []
    return unique


def _enum_weights(present: list[str], tokens: list[str]) -> list[float]:
    counts = Counter(present)
    total = sum(counts[t] for t in tokens) or 1
    return [_round_rate(counts[t] / total) for t in tokens]


def _round_rate(value: float) -> float:
    return float(f"{value:.4g}")


def _float_precision(values: list[str]) -> int | None:
    precisions: list[int] = []
    for value in values:
        text = value.strip().replace(",", "")
        if "." not in text:
            precisions.append(0)
            continue
        frac = text.split(".")[-1]
        # Ignore exponent notation.
        if "e" in text.lower():
            return None
        precisions.append(len(frac))
    if not precisions:
        return None
    return min(max(precisions), 6)


def _num(value: float, precision: int | None) -> float | int:
    if precision == 0 or (precision is None and value == int(value)):
        return int(value)
    if precision is None:
        return float(f"{value:.6g}")
    return round(value, precision)


def _infer_foreign_keys(schema: Schema) -> None:
    """When several CSVs are profiled together, wire ``foo_id`` to ``foo.id``."""
    tables = schema.table_map()
    # Prefer exact table name, then a simple English singular (orders -> order).
    aliases: dict[str, str] = {}
    for name in tables:
        aliases[name] = name
        if name.endswith("ies") and len(name) > 3:
            aliases[name[:-3] + "y"] = name
        elif name.endswith("ses") and len(name) > 3:
            aliases[name[:-2]] = name
        elif name.endswith("s") and len(name) > 1:
            aliases[name[:-1]] = name

    for table in schema.tables:
        for fld in table.fields:
            if not fld.name.endswith("_id") or fld.name == "id":
                continue
            stem = fld.name[:-3]  # drop _id
            parent = aliases.get(stem)
            if not parent or parent == table.name:
                continue
            parent_table = tables[parent]
            if "id" not in parent_table.field_map():
                continue
            # Only convert numeric or id-like columns.
            if fld.type not in {"id", "int", "uuid", "string"}:
                continue
            fld.type = "fk"
            fld.table = parent
            fld.field = "id"
            fld.unique = False
            fld.min = None
            fld.max = None
            fld.start = 1
