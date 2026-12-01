"""Generate deterministic, relationally consistent rows from a schema."""

from __future__ import annotations

import hashlib
import random
from typing import Any, Mapping

from relseed.errors import RelSeedError
from relseed.schema import Field, Schema, Table, load_schema, topological_tables
from relseed.types import DrawContext, generate_value

DEFAULT_SEED = 42
UNIQUE_ATTEMPTS = 2000


def table_seed(master: int, table_name: str) -> int:
    """Derive a stable per-table seed so tables are independently deterministic."""
    digest = hashlib.sha256(f"{master}:{table_name}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False) % (2**32)


def generate(
    schema: Schema | str | Mapping[str, Any],
    seed: int | None = None,
    rows: Mapping[str, int] | int | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return ``{table_name: [row, ...]}`` for every table in the schema.

    Generation is deterministic for a given schema, seed and row counts.
    Foreign keys always point at a non-null value in the parent table.
    """
    if not isinstance(schema, Schema):
        schema = load_schema(schema)
    master = DEFAULT_SEED if seed is None else int(seed)
    if seed is None and schema.seed is not None:
        master = int(schema.seed)

    row_counts = _resolve_rows(schema, rows)
    order = topological_tables(schema)
    tables = schema.table_map()
    out: dict[str, list[dict[str, Any]]] = {}
    for name in order:
        table = tables[name]
        count = row_counts[name]
        rng = random.Random(table_seed(master, name))
        out[name] = _generate_table(table, count, rng, out)
    return out


def _resolve_rows(schema: Schema, rows: Mapping[str, int] | int | None) -> dict[str, int]:
    counts = {table.name: table.rows for table in schema.tables}
    if rows is None:
        return counts
    if isinstance(rows, int):
        if rows < 0:
            raise RelSeedError("row count cannot be negative")
        return {name: rows for name in counts}
    unknown = set(rows) - set(counts)
    if unknown:
        raise RelSeedError("unknown table(s) in --rows: " + ", ".join(sorted(unknown)))
    for name, count in rows.items():
        count = int(count)
        if count < 0:
            raise RelSeedError(f"row count for {name} cannot be negative")
        counts[name] = count
    return counts


def _generate_table(
    table: Table,
    count: int,
    rng: random.Random,
    parents: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    seen: dict[str, set[Any]] = {fld.name: set() for fld in table.fields if fld.unique}
    rows: list[dict[str, Any]] = []
    for index in range(count):
        row: dict[str, Any] = {}
        for fld in table.fields:
            row[fld.name] = _draw_field(fld, index, rng, parents, seen, row)
        rows.append(row)
    return rows


def _draw_field(
    fld: Field,
    index: int,
    rng: random.Random,
    parents: dict[str, list[dict[str, Any]]],
    seen: dict[str, set[Any]],
    row: dict[str, Any],
) -> Any:
    if fld.nullable and rng.random() < fld.nullable:
        return None
    # Sequence ids are unique by construction; skip the retry loop.
    if fld.type == "id" or (fld.type == "const" and not fld.unique):
        ctx = DrawContext(rng=rng, row_index=index, field=fld, parents=parents, row=row)
        return generate_value(ctx)

    unique = fld.unique or fld.name in seen
    attempts = UNIQUE_ATTEMPTS if unique else 1
    last_error: Exception | None = None
    for _ in range(attempts):
        ctx = DrawContext(rng=rng, row_index=index, field=fld, parents=parents, row=row)
        try:
            value = generate_value(ctx)
        except RelSeedError as exc:
            last_error = exc
            continue
        if unique:
            bucket = seen.setdefault(fld.name, set())
            if value in bucket:
                continue
            bucket.add(value)
        return value
    if last_error:
        raise last_error
    raise RelSeedError(
        f"could not produce a unique value for {fld.name} after {attempts} attempts; "
        "widen the range, add more enum values, or generate fewer rows"
    )
