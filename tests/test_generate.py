from __future__ import annotations

from decimal import Decimal

import pytest

from relseed.errors import RelSeedError
from relseed.generate import generate

SHOP = {
    "version": 1,
    "seed": 42,
    "tables": {
        "customers": {
            "rows": 5,
            "fields": {
                "id": "id",
                "email": {"type": "email", "unique": True},
                "status": {"type": "enum", "values": ["a", "b"]},
            },
        },
        "orders": {
            "rows": 12,
            "fields": {
                "id": "id",
                "customer_id": {"type": "fk", "table": "customers", "field": "id"},
                "total": {"type": "decimal", "min": 1, "max": 10, "precision": 2},
            },
        },
    },
}


def test_deterministic_seed():
    a = generate(SHOP, seed=42)
    b = generate(SHOP, seed=42)
    c = generate(SHOP, seed=43)
    assert a == b
    assert a != c


def test_schema_seed_used_when_not_overridden():
    one = generate(SHOP)
    two = generate(SHOP, seed=42)
    assert one == two


def test_foreign_keys_resolve():
    tables = generate(SHOP, seed=1)
    ids = {row["id"] for row in tables["customers"]}
    assert ids == {1, 2, 3, 4, 5}
    for row in tables["orders"]:
        assert row["customer_id"] in ids


def test_unique_emails():
    tables = generate(SHOP, seed=9)
    emails = [row["email"] for row in tables["customers"]]
    assert len(emails) == len(set(emails))
    assert all(
        e.endswith((".example.com", ".example.org", ".example.net"))
        or e.rsplit("@", 1)[-1] in {"example.com", "example.org", "example.net"}
        for e in emails
    )


def test_row_override_int():
    tables = generate(SHOP, seed=1, rows=3)
    assert len(tables["customers"]) == 3
    assert len(tables["orders"]) == 3


def test_row_override_per_table():
    tables = generate(SHOP, seed=1, rows={"customers": 2, "orders": 7})
    assert len(tables["customers"]) == 2
    assert len(tables["orders"]) == 7
    ids = {row["id"] for row in tables["customers"]}
    assert all(row["customer_id"] in ids for row in tables["orders"])


def test_nullable_rate_is_respected():
    schema = {
        "tables": {
            "t": {
                "rows": 200,
                "fields": {
                    "id": "id",
                    "note": {"type": "string", "nullable": 0.25},
                },
            }
        }
    }
    rows = generate(schema, seed=0)["t"]
    missing = sum(1 for r in rows if r["note"] is None)
    # With 200 rows, 25% should land near 50; allow a wide but not trivial band.
    assert 30 <= missing <= 70


def test_unique_exhaustion():
    schema = {
        "tables": {
            "t": {
                "rows": 5,
                "fields": {"label": {"type": "enum", "values": ["only"], "unique": True}},
            }
        }
    }
    with pytest.raises(RelSeedError, match="unique"):
        generate(schema, seed=1)


def test_id_start_and_step():
    schema = {
        "tables": {"t": {"rows": 3, "fields": {"id": {"type": "id", "start": 100, "step": 5}}}}
    }
    rows = generate(schema, seed=1)["t"]
    assert [r["id"] for r in rows] == [100, 105, 110]


def test_decimal_precision():
    schema = {
        "tables": {
            "t": {
                "rows": 20,
                "fields": {"price": {"type": "decimal", "min": 1, "max": 2, "precision": 2}},
            }
        }
    }
    rows = generate(schema, seed=2)["t"]
    for row in rows:
        assert isinstance(row["price"], Decimal)
        assert row["price"] == row["price"].quantize(Decimal("0.01"))


def test_unknown_row_table():
    with pytest.raises(RelSeedError, match="unknown table"):
        generate(SHOP, rows={"nope": 1})


def test_example_shop_integrity(shop_schema_path):
    tables = generate(shop_schema_path, seed=42)
    customer_ids = {r["id"] for r in tables["customers"]}
    product_ids = {r["id"] for r in tables["products"]}
    order_ids = {r["id"] for r in tables["orders"]}
    assert all(r["customer_id"] in customer_ids for r in tables["orders"])
    assert all(r["order_id"] in order_ids for r in tables["order_items"])
    assert all(r["product_id"] in product_ids for r in tables["order_items"])
