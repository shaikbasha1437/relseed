"""Command line for relseed: generate, profile, check."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from relseed import __version__
from relseed.check import leak_check
from relseed.errors import RelSeedError
from relseed.generate import generate
from relseed.profile import profile_path, write_profile
from relseed.schema import dump_schema, load_schema
from relseed.writers import FORMATS, columns_from_schema, write_tables

EXIT_OK = 0
EXIT_FAIL = 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except RelSeedError as exc:
        print(f"relseed: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except BrokenPipeError:
        return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="relseed",
        description=(
            "Generate privacy-safe synthetic test data from a schema, "
            "or infer a schema from a CSV without copying personal values."
        ),
    )
    parser.add_argument("--version", action="version", version=f"relseed {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="generate tables from a YAML or JSON schema")
    gen.add_argument("schema", help="path to a schema file, or - for stdin")
    gen.add_argument(
        "-o",
        "--output",
        default="-",
        help=(
            "output directory, or a single file if the schema has one table "
            "(default: stdout as JSON Lines / JSON)"
        ),
    )
    gen.add_argument(
        "-f",
        "--format",
        choices=FORMATS,
        default=None,
        help="output format (default: inferred from -o, or jsonl on stdout)",
    )
    gen.add_argument("--seed", type=int, default=None, help="override the schema seed")
    gen.add_argument(
        "-n",
        "--rows",
        action="append",
        default=[],
        metavar="SPEC",
        help="row count: an integer for every table, or TABLE=COUNT (repeatable)",
    )
    gen.add_argument(
        "--check",
        action="store_true",
        help="run a leak check on the generated rows and fail if it finds issues",
    )
    gen.set_defaults(handler=_cmd_generate)

    prof = sub.add_parser(
        "profile",
        help="infer a schema from a CSV file or a directory of CSVs",
    )
    prof.add_argument("path", help="CSV file or directory of CSV files")
    prof.add_argument(
        "-o",
        "--output",
        default="-",
        help="schema file to write (default: stdout)",
    )
    prof.add_argument(
        "-n",
        "--rows",
        type=int,
        default=None,
        help="default row count to store in the schema (default: the input length)",
    )
    prof.add_argument("--seed", type=int, default=42, help="seed to store in the schema")
    prof.set_defaults(handler=_cmd_profile)

    chk = sub.add_parser(
        "check",
        help="scan generated rows for source-row leaks and real-looking PII",
    )
    chk.add_argument("path", help="CSV/JSON Lines file or a directory of them")
    chk.add_argument(
        "--against",
        default=None,
        help="optional source file or directory to compare against",
    )
    chk.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="report_format",
        help="report format (default: text)",
    )
    chk.set_defaults(handler=_cmd_check)
    return parser


def _cmd_generate(args: argparse.Namespace) -> int:
    schema = load_schema(_read_schema_arg(args.schema))
    row_spec = _parse_rows(args.rows, [table.name for table in schema.tables])
    tables = generate(schema, seed=args.seed, rows=row_spec)

    if args.check:
        report = leak_check(tables)
        if not report.ok:
            sys.stderr.write(report.format_text())
            return EXIT_FAIL

    fmt = args.format
    dest = args.output
    if dest in {"", "-"}:
        _write_stdout(tables, fmt or "jsonl")
        return EXIT_OK

    dest_path = Path(dest)
    if fmt is None:
        fmt = _infer_format(dest_path)
    columns = columns_from_schema(schema.tables)
    written = write_tables(tables, dest_path, fmt, columns=columns)
    for path in written:
        print(path)
    return EXIT_OK


def _read_schema_arg(value: str) -> str:
    if value == "-":
        return sys.stdin.read()
    path = Path(value)
    if not path.exists():
        raise RelSeedError(f"schema file not found: {value}")
    return str(path)


def _parse_rows(specs: list[str], table_names: list[str]) -> dict[str, int] | int | None:
    if not specs:
        return None
    mapping: dict[str, int] = {}
    bare: int | None = None
    for spec in specs:
        if "=" in spec:
            name, _, raw = spec.partition("=")
            name = name.strip()
            if not name:
                raise RelSeedError(f"invalid --rows value {spec!r}")
            try:
                mapping[name] = int(raw)
            except ValueError as exc:
                raise RelSeedError(f"invalid --rows count in {spec!r}") from exc
        else:
            try:
                bare = int(spec)
            except ValueError as exc:
                raise RelSeedError(f"invalid --rows value {spec!r}; use N or TABLE=N") from exc
    if mapping and bare is not None:
        return {name: mapping.get(name, bare) for name in table_names}
    if mapping:
        return mapping
    return bare


def _write_stdout(tables: dict, fmt: str) -> None:
    if fmt == "jsonl" and len(tables) == 1:
        rows = next(iter(tables.values()))
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, default=_json_default))
        return
    print(json.dumps(tables, ensure_ascii=False, indent=2, default=_json_default))


def _json_default(value: object) -> object:
    if isinstance(value, Decimal):
        if value == value.to_integral():
            return int(value)
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()  # type: ignore[no-any-return]
    raise TypeError(type(value))


def _infer_format(dest: Path) -> str:
    suffix = dest.suffix.lower().lstrip(".")
    if suffix == "json":
        return "jsonl"
    if suffix in FORMATS:
        return suffix
    return "csv"


def _cmd_profile(args: argparse.Namespace) -> int:
    schema = profile_path(args.path, rows=args.rows, seed=args.seed)
    if args.output in {"", "-"}:
        sys.stdout.write(dump_schema(schema))
        return EXIT_OK
    path = write_profile(schema, args.output)
    print(path)
    return EXIT_OK


def _cmd_check(args: argparse.Namespace) -> int:
    report = leak_check(args.path, against=args.against)
    if args.report_format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        sys.stdout.write(report.format_text())
    return EXIT_OK if report.ok else EXIT_FAIL
