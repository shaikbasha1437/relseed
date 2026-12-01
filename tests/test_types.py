from __future__ import annotations

import random
import re
from datetime import date

from relseed.generate import generate
from relseed.schema import Field
from relseed.types import DrawContext, generate_value


def _ctx(kind: str, seed: int = 1, **kwargs) -> DrawContext:
    return DrawContext(
        rng=random.Random(seed),
        row_index=0,
        field=Field(name="f", type=kind, **kwargs),
        parents={},
    )


def test_email_reserved_domain():
    for seed in range(40):
        value = generate_value(_ctx("email", seed))
        assert value.rsplit("@", 1)[1] in {"example.com", "example.org", "example.net"}
        assert re.match(r"^[a-z0-9.]+@[a-z.]+$", value)


def test_phone_555_01xx_style():
    for seed in range(40):
        value = generate_value(_ctx("phone", seed))
        assert re.match(r"^\+1-555-01\d-\d{4}$", value)


def test_phone_formats():
    national = generate_value(_ctx("phone", 1, format="national"))
    assert re.match(r"^\(555\) 01\d-\d{4}$", national)
    digits = generate_value(_ctx("phone", 1, format="digits"))
    assert re.match(r"^55501\d\d{4}$", digits)


def test_uuid_version_and_variant():
    value = generate_value(_ctx("uuid", 3))
    assert value[14] == "4"
    assert value[19] in {"8", "9", "a", "b"}
    a = generate_value(_ctx("uuid", 3))
    b = generate_value(_ctx("uuid", 3))
    assert a == b


def test_ipv4_documentation_range():
    prefixes = ("192.0.2.", "198.51.100.", "203.0.113.")
    for seed in range(30):
        value = generate_value(_ctx("ipv4", seed))
        assert value.startswith(prefixes)


def test_url_example_domain():
    value = generate_value(_ctx("url", 4))
    assert value.startswith("https://example.")


def test_zip_unused_range():
    for seed in range(50):
        value = generate_value(_ctx("zip", seed))
        assert re.match(r"^\d{5}$", value)
        assert 1 <= int(value) <= 499


def test_date_bounds():
    for seed in range(20):
        value = generate_value(_ctx("date", seed, min="2024-01-10", max="2024-01-20"))
        d = date.fromisoformat(value)
        assert date(2024, 1, 10) <= d <= date(2024, 1, 20)


def test_const_and_enum_weights():
    const = generate_value(_ctx("const", 1, value="fixed"))
    assert const == "fixed"
    picks = [generate_value(_ctx("enum", s, values=["a", "b"], weights=[1, 0])) for s in range(20)]
    assert set(picks) == {"a"}


def test_name_parts():
    full = generate_value(_ctx("name", 2))
    assert len(full.split()) == 2
    first = generate_value(_ctx("first_name", 2))
    last = generate_value(_ctx("last_name", 2))
    assert first.isalpha()
    assert last.replace(" ", "").isalpha() or last


def test_address_shape():
    value = generate_value(_ctx("address", 5))
    assert ", " in value
    assert re.search(r"\d{5}$", value)


def test_all_types_smoke():
    schema = {
        "tables": {
            "parent": {"rows": 3, "fields": {"id": "id"}},
            "t": {
                "rows": 5,
                "fields": {
                    "id": "id",
                    "uuid": "uuid",
                    "flag": "bool",
                    "n": {"type": "int", "min": 1, "max": 9},
                    "f": {"type": "float", "min": 0, "max": 1, "precision": 3},
                    "d": {"type": "decimal", "min": 1, "max": 2, "precision": 2},
                    "e": {"type": "enum", "values": ["x", "y"]},
                    "name": "name",
                    "first_name": "first_name",
                    "last_name": "last_name",
                    "email": "email",
                    "phone": "phone",
                    "date": "date",
                    "datetime": "datetime",
                    "string": "string",
                    "text": "text",
                    "company": "company",
                    "street": "street",
                    "city": "city",
                    "state": "state",
                    "state_abbr": "state_abbr",
                    "country": "country",
                    "zip": "zip",
                    "address": "address",
                    "url": "url",
                    "ipv4": "ipv4",
                    "const": {"type": "const", "value": "ok"},
                    "parent_id": {"type": "fk", "table": "parent", "field": "id"},
                },
            },
        }
    }
    tables = generate(schema, seed=11)
    assert len(tables["t"]) == 5
    assert all(r["const"] == "ok" for r in tables["t"])
