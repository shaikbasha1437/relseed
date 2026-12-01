from __future__ import annotations

import json

import pytest

from relseed.errors import RelSeedError
from relseed.schema import dump_schema, load_schema, parse_nullable, topological_tables


def test_load_yaml_example(shop_schema_path):
    schema = load_schema(shop_schema_path)
    assert [t.name for t in schema.tables] == [
        "customers",
        "products",
        "orders",
        "order_items",
    ]
    order = topological_tables(schema)
    assert order.index("customers") < order.index("orders")
    assert order.index("orders") < order.index("order_items")
    assert order.index("products") < order.index("order_items")


def test_load_json_string():
    schema = load_schema(
        json.dumps(
            {
                "version": 1,
                "seed": 7,
                "tables": {"t": {"rows": 3, "fields": {"id": "id", "flag": {"type": "bool"}}}},
            }
        )
    )
    assert schema.seed == 7
    assert schema.tables[0].field_map()["flag"].type == "bool"


def test_load_mapping():
    schema = load_schema(
        {"tables": {"people": {"fields": {"id": {"type": "id"}, "email": {"type": "email"}}}}}
    )
    assert schema.tables[0].name == "people"


def test_type_aliases():
    schema = load_schema(
        {
            "tables": {
                "t": {
                    "fields": {
                        "n": {"type": "integer"},
                        "choice": {"type": "category", "values": ["a", "b"]},
                        "ref": {"type": "ref", "table": "t2", "field": "id"},
                    }
                },
                "t2": {"fields": {"id": "id"}},
            }
        }
    )
    fields = schema.table_map()["t"].field_map()
    assert fields["n"].type == "int"
    assert fields["choice"].type == "enum"
    assert fields["ref"].type == "fk"


def test_reject_unknown_type():
    with pytest.raises(RelSeedError, match="unknown type"):
        load_schema({"tables": {"t": {"fields": {"x": {"type": "laser"}}}}})


def test_reject_missing_fk_target():
    with pytest.raises(RelSeedError, match="unknown table"):
        load_schema(
            {
                "tables": {
                    "t": {
                        "fields": {
                            "id": "id",
                            "other": {"type": "fk", "table": "nope", "field": "id"},
                        }
                    }
                }
            }
        )


def test_reject_fk_cycle():
    with pytest.raises(RelSeedError, match="cycle"):
        load_schema(
            {
                "tables": {
                    "a": {
                        "fields": {
                            "id": "id",
                            "b_id": {"type": "fk", "table": "b", "field": "id"},
                        }
                    },
                    "b": {
                        "fields": {
                            "id": "id",
                            "a_id": {"type": "fk", "table": "a", "field": "id"},
                        }
                    },
                }
            }
        )


def test_reject_self_reference():
    with pytest.raises(RelSeedError, match="self-reference"):
        load_schema(
            {
                "tables": {
                    "t": {
                        "fields": {
                            "id": "id",
                            "parent": {"type": "fk", "table": "t", "field": "id"},
                        }
                    }
                }
            }
        )


def test_reject_bad_identifier():
    with pytest.raises(RelSeedError, match="identifier"):
        load_schema({"tables": {"has-hyphen": {"fields": {"id": "id"}}}})


def test_nullable_percent():
    assert parse_nullable(0.25) == 0.25
    assert parse_nullable(25) == 0.25
    assert parse_nullable(0) == 0
    with pytest.raises(RelSeedError):
        parse_nullable(-1)
    with pytest.raises(RelSeedError):
        parse_nullable(250)


def test_enum_requires_values():
    with pytest.raises(RelSeedError, match="values"):
        load_schema({"tables": {"t": {"fields": {"c": {"type": "enum"}}}}})


def test_dump_roundtrip(tmp_path, shop_schema_path):
    schema = load_schema(shop_schema_path)
    out = tmp_path / "round.yaml"
    text = dump_schema(schema, out)
    assert "customers:" in text
    again = load_schema(out)
    assert [t.name for t in again.tables] == [t.name for t in schema.tables]


def test_dump_json(tmp_path):
    schema = load_schema({"tables": {"t": {"fields": {"id": "id"}}}})
    dest = tmp_path / "s.json"
    dump_schema(schema, dest)
    data = json.loads(dest.read_text())
    assert data["tables"]["t"]["fields"]["id"]["type"] == "id"


def test_unsupported_version():
    with pytest.raises(RelSeedError, match="version"):
        load_schema({"version": 99, "tables": {"t": {"fields": {"id": "id"}}}})


def test_missing_file(tmp_path):
    with pytest.raises(RelSeedError, match="not found"):
        load_schema(tmp_path / "nope.yaml")
