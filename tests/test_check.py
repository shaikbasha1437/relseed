from __future__ import annotations

import csv
from pathlib import Path

from relseed.check import leak_check
from relseed.generate import generate


def _write_csv(path: Path, header: list[str], rows: list[list[object]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
    return path


def test_generated_data_passes_leak_check(shop_schema_path):
    tables = generate(shop_schema_path, seed=42)
    report = leak_check(tables)
    assert report.ok, report.format_text()
    assert report.pattern_findings == 0


def test_flags_real_looking_email_and_phone():
    rows = [
        {"email": "ada@gmail.com", "phone": "+1-555-010-0001"},
        {"email": "sam@example.com", "phone": "212-414-7788"},
    ]
    report = leak_check(rows)
    kinds = {f.kind for f in report.findings}
    assert "email" in kinds
    assert "phone" in kinds
    assert not report.ok


def test_allows_reserved_email_and_555_phone():
    rows = [
        {"email": "ada.lee1@example.com", "phone": "+1-555-010-0042"},
        {"email": "sam.kim2@example.org", "phone": "(555) 019-1000"},
        {"email": "ops@example.net", "phone": "555-555-0100"},
        {"email": "bot@demo.test", "phone": "+1-212-555-0199"},
    ]
    report = leak_check(rows)
    assert report.ok, report.format_text()


def test_exact_row_match_and_identifying_overlap(tmp_path: Path):
    source = _write_csv(
        tmp_path / "source.csv",
        ["id", "email", "name"],
        [[1, "ada@gmail.com", "Ada Lee"], [2, "sam@gmail.com", "Sam Kim"]],
    )
    output = _write_csv(
        tmp_path / "output.csv",
        ["id", "email", "name"],
        [
            [1, "ada@gmail.com", "Ada Lee"],  # exact match + real email
            [9, "sam@gmail.com", "Other"],  # identifying overlap
            [3, "lee@example.com", "Lee Example"],
        ],
    )
    report = leak_check(output, against=source)
    kinds = {f.kind for f in report.findings}
    assert "exact_match" in kinds
    assert "value_overlap" in kinds
    assert report.exact_matches == 1
    assert report.value_overlaps == 1
    # The leftover real Gmail address on the overlap row is also a pattern finding
    # if present; the exact-match row is not scanned further only for overlap,
    # but pattern scan still runs on all rows.
    assert not report.ok


def test_flags_ssn_and_public_ip_and_card():
    rows = [
        {"ssn": "219-09-9999", "ip": "8.8.8.8", "card": "4111111111111111"},
        {"ssn": "000-00-0001", "ip": "192.0.2.44", "card": "not-a-card"},
    ]
    report = leak_check(rows)
    kinds = {f.kind for f in report.findings}
    assert "ssn" in kinds
    assert "ipv4" in kinds
    # The well-known Visa test card should not be flagged.
    assert "card" not in kinds
    # A Luhn-valid non-test number should be flagged.
    luhn_rows = [{"card": "4012888888881882"}]  # may or may not be luhn
    # Use a constructed Luhn-valid number that is not in the test list.
    # 4242424242424242 is a Stripe test card — treat as a finding unless listed.
    luhn_rows = [{"card": "4242424242424242"}]
    card_report = leak_check(luhn_rows)
    assert any(f.kind == "card" for f in card_report.findings)


def test_json_and_text_report_shape(tmp_path: Path):
    path = tmp_path / "ok.jsonl"
    path.write_text('{"email":"a@example.com","phone":"+1-555-011-0001"}\n')
    report = leak_check(path)
    assert report.ok
    text = report.format_text()
    assert "PASS" in text
    data = report.to_dict()
    assert data["ok"] is True
