"""Leak check: flag output that matches a source row or looks like real PII."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from relseed.catalog import EMAIL_DOMAINS
from relseed.errors import RelSeedError

# RFC 2606 / RFC 6761 reserved names.
RESERVED_EMAIL_DOMAINS = frozenset(EMAIL_DOMAINS) | {
    "example.edu",
    "localhost",
}
RESERVED_TLDS = frozenset({"example", "test", "invalid", "localhost"})

EMAIL_RE = re.compile(r"\b([A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,})\b", re.I)
# NANP: optional +1, then 10 digits, allowing common punctuation.
NANP_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s\-.]?)?\(?([2-9]\d{2})\)?[\s\-.]?([2-9]\d{2})[\s\-.]?(\d{4})(?!\d)"
)
# A looser 555-01x-xxxx form that uses the unassigned 555 area code.
FAKE_555_RE = re.compile(r"(?<!\d)(?:\+?1[\s\-.]?)?\(?555\)?[\s\-.]?(01\d)[\s\-.]?(\d{4})(?!\d)")
SSN_RE = re.compile(r"(?<!\d)(\d{3})-(\d{2})-(\d{4})(?!\d)")
# 13-19 digit sequences, optional spaces or dashes, checked with Luhn later.
CARD_RE = re.compile(r"(?<!\d)((?:\d[ \-]*?){13,19})(?!\d)")
IPV4_RE = re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3})\b")

# Well-known payment-card test prefixes (not a complete list).
TEST_CARD_PREFIXES = (
    "4111111111111111",
    "4000000000000002",
    "5555555555554444",
    "5105105105105100",
    "378282246310005",
    "371449635398431",
    "6011111111111117",
    "4012888888881881",
    "4222222222222",
)


# Documentation / this-host / private IPv4 ranges that are not public PII.
def _ip_ok(parts: tuple[int, int, int, int]) -> bool:
    a, b, c, d = parts  # noqa: ARG001
    if a == 127:
        return True
    if a == 10:
        return True
    if a == 192 and b == 168:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 169 and b == 254:
        return True
    if a == 0 or a >= 224:
        return True
    # RFC 5737 documentation ranges
    if a == 192 and b == 0 and c == 2:
        return True
    if a == 198 and b == 51 and c == 100:
        return True
    if a == 203 and b == 0 and c == 113:
        return True
    # RFC 6890: 192.0.0.0/24 (except some), TEST-NET already covered
    if a == 198 and 18 <= b <= 19:
        return True
    return False


IDENTIFYING_COLUMNS = re.compile(
    r"^(email|e_mail|mail|phone|mobile|tel|telephone|ssn|social|"
    r"name|full_name|firstname|first_name|lastname|last_name)$",
    re.I,
)


@dataclass
class Finding:
    kind: str
    message: str
    table: str | None = None
    row: int | None = None
    column: str | None = None
    value: str | None = None


@dataclass
class LeakReport:
    output_rows: int = 0
    source_rows: int = 0
    exact_matches: int = 0
    value_overlaps: int = 0
    pattern_findings: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ok"] = self.ok
        return data

    def format_text(self) -> str:
        lines = [
            "relseed leak check",
            f"  output rows:            {self.output_rows}",
            f"  source rows compared:   {self.source_rows}",
            f"  exact row matches:      {self.exact_matches}",
            f"  identifying overlaps:   {self.value_overlaps}",
            f"  pattern findings:       {self.pattern_findings}",
        ]
        if self.findings:
            lines.append("  findings:")
            for item in self.findings:
                loc = _location(item)
                lines.append(f"    - {loc}{item.message}")
        lines.append(f"  result: {'PASS' if self.ok else 'FAIL'}")
        return "\n".join(lines) + "\n"


def _location(item: Finding) -> str:
    parts: list[str] = []
    if item.table:
        parts.append(item.table)
    if item.row is not None:
        parts.append(f"row {item.row}")
    if item.column:
        parts.append(item.column)
    if not parts:
        return ""
    return "[" + ", ".join(parts) + "] "


def leak_check(
    output: str | Path | dict[str, list[dict[str, Any]]] | list[dict[str, Any]],
    against: str | Path | dict[str, list[dict[str, Any]]] | list[dict[str, Any]] | None = None,
    table: str | None = None,
) -> LeakReport:
    """Inspect generated rows for source-row leaks and real-looking PII."""
    out_tables = _load_tables(output, default_name=table or "output")
    src_tables = (
        _load_tables(against, default_name=table or "source") if against is not None else {}
    )
    report = LeakReport()
    report.output_rows = sum(len(rows) for rows in out_tables.values())
    report.source_rows = sum(len(rows) for rows in src_tables.values())

    if src_tables:
        _compare(out_tables, src_tables, report)

    for name, rows in out_tables.items():
        columns = list(rows[0].keys()) if rows else []
        for index, row in enumerate(rows, start=1):
            for col in columns:
                value = row.get(col)
                if value is None or value == "":
                    continue
                text = str(value)
                for finding in _scan_text(text):
                    finding.table = name
                    finding.row = index
                    finding.column = col
                    finding.value = _clip(text)
                    report.findings.append(finding)
                    report.pattern_findings += 1
    return report


def _compare(
    out_tables: dict[str, list[dict[str, Any]]],
    src_tables: dict[str, list[dict[str, Any]]],
    report: LeakReport,
) -> None:
    # Match by name when possible, otherwise compare every output table to every source.
    pairs: list[tuple[str, list[dict[str, Any]], str, list[dict[str, Any]]]] = []
    if set(out_tables) & set(src_tables):
        for name in out_tables:
            if name in src_tables:
                pairs.append((name, out_tables[name], name, src_tables[name]))
    elif len(out_tables) == 1 and len(src_tables) == 1:
        o_name, o_rows = next(iter(out_tables.items()))
        s_name, s_rows = next(iter(src_tables.items()))
        pairs.append((o_name, o_rows, s_name, s_rows))
    else:
        for o_name, o_rows in out_tables.items():
            for s_name, s_rows in src_tables.items():
                pairs.append((o_name, o_rows, s_name, s_rows))

    for o_name, o_rows, s_name, s_rows in pairs:
        src_sigs = {_row_signature(row) for row in s_rows}
        src_index = _identifying_index(s_rows)
        for index, row in enumerate(o_rows, start=1):
            sig = _row_signature(row)
            if sig in src_sigs and sig != ():
                report.exact_matches += 1
                report.findings.append(
                    Finding(
                        kind="exact_match",
                        message=f"row is identical to a row in the source table {s_name}",
                        table=o_name,
                        row=index,
                    )
                )
                continue
            overlaps = _identifying_hits(row, src_index)
            if overlaps:
                report.value_overlaps += 1
                cols = ", ".join(overlaps)
                report.findings.append(
                    Finding(
                        kind="value_overlap",
                        message=f"identifying value(s) also appear in source {s_name}: {cols}",
                        table=o_name,
                        row=index,
                    )
                )


def _row_signature(row: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    items: list[tuple[str, str]] = []
    for key in sorted(row):
        value = row[key]
        if value is None or value == "":
            continue
        items.append((str(key).lower(), str(value).strip().lower()))
    return tuple(items)


def _identifying_index(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    for row in rows:
        for key, value in row.items():
            if value is None or value == "":
                continue
            if IDENTIFYING_COLUMNS.match(str(key)) or _looks_identifying(str(value)):
                bucket = index.setdefault(str(key).lower(), set())
                bucket.add(str(value).strip().lower())
    return index


def _looks_identifying(value: str) -> bool:
    return bool(EMAIL_RE.search(value) or NANP_RE.search(value) or FAKE_555_RE.search(value))


def _identifying_hits(row: dict[str, Any], index: dict[str, set[str]]) -> list[str]:
    hits: list[str] = []
    for key, value in row.items():
        if value is None or value == "":
            continue
        text = str(value).strip().lower()
        bucket = index.get(str(key).lower())
        if bucket and text in bucket:
            hits.append(str(key))
            continue
        # Also flag the same email/phone appearing under a different column name.
        if _looks_identifying(str(value)):
            for source_col, values in index.items():
                if text in values and source_col != str(key).lower():
                    hits.append(f"{key} (matches source {source_col})")
    return hits


def _scan_text(text: str) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_scan_emails(text))
    findings.extend(_scan_phones(text))
    findings.extend(_scan_ssn(text))
    findings.extend(_scan_cards(text))
    findings.extend(_scan_ips(text))
    return findings


def _scan_emails(text: str) -> list[Finding]:
    out: list[Finding] = []
    for match in EMAIL_RE.finditer(text):
        email = match.group(1)
        domain = email.rsplit("@", 1)[-1].lower()
        tld = domain.rsplit(".", 1)[-1]
        if domain in RESERVED_EMAIL_DOMAINS or tld in RESERVED_TLDS or domain.endswith(".example"):
            continue
        out.append(
            Finding(
                kind="email",
                message=(
                    f"email {email} uses a non-reserved domain (expected example.com / .org / .net)"
                ),
            )
        )
    return out


def _scan_phones(text: str) -> list[Finding]:
    out: list[Finding] = []
    claimed: set[tuple[int, int]] = set()
    # Safe 555-01x-xxxx in the unassigned 555 area code.
    for match in FAKE_555_RE.finditer(text):
        claimed.add(match.span())
    for match in NANP_RE.finditer(text):
        if any(_overlaps(match.span(), span) for span in claimed):
            continue
        area, exchange, station = match.group(1), match.group(2), match.group(3)
        if _is_reserved_nanp(area, exchange, station):
            continue
        pretty = f"+1-{area}-{exchange}-{station}"
        out.append(
            Finding(
                kind="phone",
                message=(
                    f"phone {pretty} looks like a real NANP number "
                    "(fictional numbers use area code 555 with exchange 01x, "
                    "or exchange 555 and station 0100-0199)"
                ),
            )
        )
    return out


def _is_reserved_nanp(area: str, exchange: str, station: str) -> bool:
    if area == "555" and exchange.startswith("01"):
        return True
    if exchange == "555" and 100 <= int(station) <= 199:
        return True
    return False


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _scan_ssn(text: str) -> list[Finding]:
    out: list[Finding] = []
    for match in SSN_RE.finditer(text):
        area, group, serial = match.group(1), match.group(2), match.group(3)
        # SSA never issued 000, 666, or 900-999 areas, or 00 groups, or 0000 serials.
        if area in {"000", "666"} or area[0] == "9" or group == "00" or serial == "0000":
            continue
        out.append(
            Finding(
                kind="ssn",
                message=f"value {area}-{group}-{serial} looks like a real Social Security number",
            )
        )
    return out


def _scan_cards(text: str) -> list[Finding]:
    out: list[Finding] = []
    for match in CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(1))
        if not 13 <= len(digits) <= 19:
            continue
        if digits in TEST_CARD_PREFIXES:
            continue
        if not _luhn_ok(digits):
            continue
        # Avoid flagging ids / year sequences packed together: require a typical IIN start.
        if digits[0] not in {"2", "3", "4", "5", "6"}:
            continue
        out.append(
            Finding(
                kind="card",
                message=f"value ending in {digits[-4:]} looks like a payment card number",
            )
        )
    return out


def _luhn_ok(digits: str) -> bool:
    total = 0
    alt = False
    for ch in reversed(digits):
        n = ord(ch) - 48
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def _scan_ips(text: str) -> list[Finding]:
    out: list[Finding] = []
    for match in IPV4_RE.finditer(text):
        raw = match.group(1)
        try:
            parts = tuple(int(p) for p in raw.split("."))
        except ValueError:
            continue
        if any(p > 255 for p in parts):
            continue
        if _ip_ok(parts):  # type: ignore[arg-type]
            continue
        out.append(
            Finding(
                kind="ipv4",
                message=f"IP {raw} is not in a documentation or private range "
                "(use 192.0.2.0/24, 198.51.100.0/24 or 203.0.113.0/24)",
            )
        )
    return out


def _clip(value: str, limit: int = 80) -> str:
    value = value.replace("\n", " ")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _load_tables(
    source: str | Path | dict[str, list[dict[str, Any]]] | list[dict[str, Any]],
    default_name: str,
) -> dict[str, list[dict[str, Any]]]:
    if isinstance(source, dict) and all(isinstance(v, list) for v in source.values()):
        return {str(k): list(v) for k, v in source.items()}
    if isinstance(source, list):
        return {default_name: list(source)}
    path = Path(source)
    if not path.exists():
        raise RelSeedError(f"path not found: {path}")
    if path.is_dir():
        files = sorted(
            p
            for p in path.iterdir()
            if p.suffix.lower() in {".csv", ".jsonl", ".json", ".ndjson"} and p.is_file()
        )
        if not files:
            raise RelSeedError(f"no CSV or JSON Lines files in {path}")
        return {_table_name(p): _load_file(p) for p in files}
    return {_table_name(path): _load_file(path)}


def _table_name(path: Path) -> str:
    return path.stem


def _load_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]
    if suffix in {".jsonl", ".ndjson"}:
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict):
                raise RelSeedError(f"{path} contains a non-object JSON Lines row")
            rows.append(item)
        return rows
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and "rows" in data and isinstance(data["rows"], list):
            return data["rows"]
        raise RelSeedError(f"{path} must be a list of objects or an object with a rows list")
    raise RelSeedError(f"unsupported file type for leak check: {path}")


def load_rows(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    return _load_tables(path, default_name="table")
