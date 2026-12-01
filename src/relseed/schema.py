"""Load and validate a relseed YAML or JSON schema."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from dataclasses import field as datafield
from pathlib import Path
from typing import Any, Iterable, Mapping

from relseed.errors import RelSeedError

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Canonical type names. Aliases are rewritten to these in parse_field.
TYPES = frozenset(
    {
        "id",
        "uuid",
        "bool",
        "int",
        "float",
        "decimal",
        "enum",
        "name",
        "first_name",
        "last_name",
        "email",
        "phone",
        "date",
        "datetime",
        "string",
        "text",
        "company",
        "street",
        "city",
        "state",
        "state_abbr",
        "country",
        "zip",
        "address",
        "url",
        "ipv4",
        "const",
        "fk",
    }
)

ALIASES = {
    "integer": "int",
    "number": "float",
    "choice": "enum",
    "category": "enum",
    "boolean": "bool",
    "full_name": "name",
    "fullname": "name",
    "firstname": "first_name",
    "lastname": "last_name",
    "tel": "phone",
    "telephone": "phone",
    "mobile": "phone",
    "company_name": "company",
    "ip": "ipv4",
    "ip4": "ipv4",
    "foreign_key": "fk",
    "ref": "fk",
    "constant": "const",
    "str": "string",
    "varchar": "string",
    "timestamp": "datetime",
}

MAX_ROWS = 1_000_000


def is_ident(name: str) -> bool:
    return bool(IDENT_RE.match(name))


def parse_nullable(value: Any) -> float:
    """Return a probability in [0, 1]. Values greater than 1 are treated as percents."""
    if value is None or value is False:
        return 0.0
    if value is True:
        return 1.0
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RelSeedError(f"nullable must be a number, got {value!r}") from exc
    if number < 0:
        raise RelSeedError(f"nullable cannot be negative, got {value!r}")
    if number > 1:
        if number > 100:
            raise RelSeedError(f"nullable percent cannot exceed 100, got {value!r}")
        return number / 100.0
    return number


@dataclass
class Field:
    name: str
    type: str
    unique: bool = False
    nullable: float = 0.0
    min: Any = None
    max: Any = None
    values: list[Any] | None = None
    weights: list[float] | None = None
    table: str | None = None
    field: str | None = None
    start: int = 1
    step: int = 1
    precision: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    p_true: float = 0.5
    value: Any = None
    format: str | None = None
    extra: dict[str, Any] = datafield(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"type": self.type}
        if self.unique:
            data["unique"] = True
        if self.nullable:
            data["nullable"] = _short_float(self.nullable)
        if self.min is not None:
            data["min"] = _dump_scalar(self.min)
        if self.max is not None:
            data["max"] = _dump_scalar(self.max)
        if self.values is not None:
            data["values"] = list(self.values)
        if self.weights is not None:
            data["weights"] = [_short_float(w) for w in self.weights]
        if self.type == "fk":
            data["table"] = self.table
            data["field"] = self.field
        if self.type == "id" and self.start != 1:
            data["start"] = self.start
        if self.type == "id" and self.step != 1:
            data["step"] = self.step
        if self.precision is not None:
            data["precision"] = self.precision
        if self.min_length is not None:
            data["min_length"] = self.min_length
        if self.max_length is not None:
            data["max_length"] = self.max_length
        if self.type == "bool" and self.p_true != 0.5:
            data["p_true"] = _short_float(self.p_true)
        if self.type == "const":
            data["value"] = self.value
        if self.format:
            data["format"] = self.format
        for key, value in self.extra.items():
            data.setdefault(key, value)
        return data


@dataclass
class Table:
    name: str
    fields: list[Field]
    rows: int = 10

    def field_map(self) -> dict[str, Field]:
        return {item.name: item for item in self.fields}

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows": self.rows,
            "fields": {item.name: item.to_dict() for item in self.fields},
        }


@dataclass
class Schema:
    tables: list[Table]
    seed: int | None = 42
    version: int = 1

    def table_map(self) -> dict[str, Table]:
        return {item.name: item for item in self.tables}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"version": self.version}
        if self.seed is not None:
            data["seed"] = self.seed
        data["tables"] = {item.name: item.to_dict() for item in self.tables}
        return data


def _short_float(value: float) -> float | int:
    if abs(value - round(value)) < 1e-12:
        return int(round(value))
    return float(f"{value:.6g}")


def _dump_scalar(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def load_schema(source: str | Path | Mapping[str, Any]) -> Schema:
    """Load a schema from a path, a YAML/JSON string, or a mapping."""
    if isinstance(source, Mapping):
        return parse_schema(dict(source))
    path = Path(source)
    if path.exists() and path.is_file():
        text = path.read_text(encoding="utf-8")
        data = _parse_text(text, hint=path.suffix.lower())
        if not isinstance(data, Mapping):
            raise RelSeedError(f"schema in {path} must be a mapping")
        return parse_schema(dict(data), origin=str(path))
    if isinstance(source, Path):
        raise RelSeedError(f"schema file not found: {source}")
    # A raw YAML/JSON document passed as a string.
    data = _parse_text(str(source), hint="")
    if not isinstance(data, Mapping):
        raise RelSeedError("schema must be a mapping")
    return parse_schema(dict(data))


def _parse_text(text: str, hint: str) -> Any:
    stripped = text.lstrip()
    if hint in {".json"} or stripped.startswith("{") or stripped.startswith("["):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            if hint == ".json":
                raise RelSeedError(f"invalid JSON schema: {exc}") from exc
    try:
        import yaml
    except ImportError as exc:
        raise RelSeedError(
            "PyYAML is required to read YAML schemas. Install with: pip install relseed"
        ) from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RelSeedError(f"invalid YAML schema: {exc}") from exc


def parse_schema(data: Mapping[str, Any], origin: str | None = None) -> Schema:
    if not isinstance(data, Mapping):
        raise RelSeedError("schema must be a mapping")
    version = data.get("version", 1)
    try:
        version = int(version)
    except (TypeError, ValueError) as exc:
        raise RelSeedError("schema version must be an integer") from exc
    if version != 1:
        where = f" in {origin}" if origin else ""
        raise RelSeedError(f"unsupported schema version {version}{where}; expected 1")

    seed = data.get("seed", 42)
    if seed is not None:
        try:
            seed = int(seed)
        except (TypeError, ValueError) as exc:
            raise RelSeedError("seed must be an integer") from exc

    raw_tables = data.get("tables")
    if not raw_tables:
        raise RelSeedError("schema must define at least one table")
    if not isinstance(raw_tables, Mapping):
        raise RelSeedError("tables must be a mapping of name to table definition")

    tables: list[Table] = []
    for name, body in raw_tables.items():
        tables.append(_parse_table(str(name), body))

    schema = Schema(tables=tables, seed=seed, version=version)
    _validate_references(schema)
    return schema


def _parse_table(name: str, body: Any) -> Table:
    if not is_ident(name):
        raise RelSeedError(
            f"table name {name!r} is not a valid identifier "
            "(use letters, digits and underscore, not starting with a digit)"
        )
    if body is None:
        body = {}
    if not isinstance(body, Mapping):
        raise RelSeedError(f"table {name!r} must be a mapping")
    rows = body.get("rows", 10)
    try:
        rows = int(rows)
    except (TypeError, ValueError) as exc:
        raise RelSeedError(f"table {name!r} rows must be an integer") from exc
    if rows < 0:
        raise RelSeedError(f"table {name!r} rows cannot be negative")
    if rows > MAX_ROWS:
        raise RelSeedError(f"table {name!r} rows cannot exceed {MAX_ROWS}")

    raw_fields = body.get("fields")
    if not raw_fields or not isinstance(raw_fields, Mapping):
        raise RelSeedError(f"table {name!r} must define a fields mapping")

    fields: list[Field] = []
    seen: set[str] = set()
    for field_name, spec in raw_fields.items():
        field_name = str(field_name)
        if field_name in seen:
            raise RelSeedError(f"duplicate field {field_name!r} in table {name!r}")
        seen.add(field_name)
        fields.append(_parse_field(name, field_name, spec))
    return Table(name=name, fields=fields, rows=rows)


def _parse_field(table: str, name: str, spec: Any) -> Field:
    if not is_ident(name):
        raise RelSeedError(
            f"field {table}.{name} is not a valid identifier "
            "(use letters, digits and underscore, not starting with a digit)"
        )
    if isinstance(spec, str):
        spec = {"type": spec}
    if not isinstance(spec, Mapping):
        raise RelSeedError(f"field {table}.{name} must be a type name or a mapping")

    raw_type = spec.get("type")
    if not raw_type:
        raise RelSeedError(f"field {table}.{name} is missing a type")
    kind = str(raw_type).lower()
    kind = ALIASES.get(kind, kind)
    if kind not in TYPES:
        raise RelSeedError(
            f"field {table}.{name} has unknown type {raw_type!r}. "
            f"Known types: {', '.join(sorted(TYPES))}"
        )

    unique = bool(spec.get("unique", False))
    nullable = parse_nullable(spec.get("nullable", 0))
    values = spec.get("values")
    if values is not None:
        if not isinstance(values, list) or not values:
            raise RelSeedError(f"field {table}.{name} values must be a non-empty list")
    weights = spec.get("weights")
    if weights is not None:
        if not isinstance(weights, list) or not values or len(weights) != len(values):
            raise RelSeedError(
                f"field {table}.{name} weights must be a list the same length as values"
            )
        try:
            weights = [float(w) for w in weights]
        except (TypeError, ValueError) as exc:
            raise RelSeedError(f"field {table}.{name} weights must be numbers") from exc
        if any(w < 0 for w in weights) or sum(weights) <= 0:
            raise RelSeedError(f"field {table}.{name} weights must be non-negative and sum to > 0")

    if kind == "enum" and not values:
        raise RelSeedError(f"field {table}.{name} type enum requires a values list")
    if kind == "const" and "value" not in spec:
        raise RelSeedError(f"field {table}.{name} type const requires a value")
    if kind == "fk":
        if not spec.get("table") or not spec.get("field"):
            raise RelSeedError(
                f"field {table}.{name} type fk requires table and field (the referenced column)"
            )

    start = int(spec.get("start", 1))
    step = int(spec.get("step", 1))
    if kind == "id" and step == 0:
        raise RelSeedError(f"field {table}.{name} id step cannot be 0")

    precision = spec.get("precision")
    if precision is not None:
        precision = int(precision)
        if precision < 0 or precision > 12:
            raise RelSeedError(f"field {table}.{name} precision must be between 0 and 12")

    p_true = float(spec.get("p_true", 0.5))
    if not 0 <= p_true <= 1:
        raise RelSeedError(f"field {table}.{name} p_true must be between 0 and 1")

    min_length = spec.get("min_length")
    max_length = spec.get("max_length")
    if min_length is not None:
        min_length = int(min_length)
    if max_length is not None:
        max_length = int(max_length)
    if min_length is not None and min_length < 0:
        raise RelSeedError(f"field {table}.{name} min_length cannot be negative")
    if min_length is not None and max_length is not None and min_length > max_length:
        raise RelSeedError(f"field {table}.{name} min_length cannot exceed max_length")

    known = {
        "type",
        "unique",
        "nullable",
        "min",
        "max",
        "values",
        "weights",
        "table",
        "field",
        "start",
        "step",
        "precision",
        "min_length",
        "max_length",
        "p_true",
        "value",
        "format",
    }
    extra = {k: v for k, v in spec.items() if k not in known}

    return Field(
        name=name,
        type=kind,
        unique=unique,
        nullable=nullable,
        min=spec.get("min"),
        max=spec.get("max"),
        values=list(values) if values is not None else None,
        weights=weights,
        table=str(spec["table"]) if spec.get("table") else None,
        field=str(spec["field"]) if spec.get("field") else None,
        start=start,
        step=step,
        precision=precision,
        min_length=min_length,
        max_length=max_length,
        p_true=p_true,
        value=spec.get("value"),
        format=str(spec["format"]) if spec.get("format") else None,
        extra=extra,
    )


def _validate_references(schema: Schema) -> None:
    tables = schema.table_map()
    for table in schema.tables:
        for fld in table.fields:
            if fld.type != "fk":
                continue
            parent = tables.get(fld.table or "")
            if parent is None:
                raise RelSeedError(
                    f"field {table.name}.{fld.name} references unknown table {fld.table!r}"
                )
            if fld.field not in parent.field_map():
                raise RelSeedError(
                    f"field {table.name}.{fld.name} references unknown column "
                    f"{fld.table}.{fld.field}"
                )
            if fld.table == table.name:
                raise RelSeedError(
                    f"field {table.name}.{fld.name} is a self-reference; "
                    "relseed does not generate self-referential keys"
                )
    # Cycles
    try:
        topological_tables(schema)
    except RelSeedError:
        raise


def topological_tables(schema: Schema) -> list[str]:
    """Return table names in a safe generation order (parents first)."""
    tables = schema.table_map()
    pending = {name: set() for name in tables}
    for table in schema.tables:
        for fld in table.fields:
            if fld.type == "fk" and fld.table:
                pending[table.name].add(fld.table)
    ordered: list[str] = []
    # Stable: among ready tables, keep the schema declaration order.
    declared = [t.name for t in schema.tables]
    remaining = set(declared)
    while remaining:
        ready = [
            name for name in declared if name in remaining and pending[name].isdisjoint(remaining)
        ]
        if not ready:
            cycle = ", ".join(sorted(remaining))
            raise RelSeedError(f"foreign-key cycle among tables: {cycle}")
        name = ready[0]
        ordered.append(name)
        remaining.remove(name)
    return ordered


def dump_schema(schema: Schema, path: str | Path | None = None) -> str:
    """Serialize a schema to YAML (or JSON if the path ends in .json)."""
    data = schema.to_dict()
    dest = Path(path) if path else None
    if dest and dest.suffix.lower() == ".json":
        text = json.dumps(data, indent=2, default=_json_default) + "\n"
    else:
        import yaml

        text = yaml.safe_dump(
            data,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        )
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    return text


def _json_default(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"cannot serialize {type(value)}")


def iter_table_names(schema: Schema) -> Iterable[str]:
    return (table.name for table in schema.tables)
