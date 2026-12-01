from __future__ import annotations

import csv
from pathlib import Path

import pytest

from relseed.cli import main
from relseed.errors import RelSeedError
from relseed.generate import generate
from relseed.profile import profile_csv
from relseed.schema import dump_schema, load_schema
from relseed.writers import write_parquet


def _write_csv(path: Path, header: list[str], rows: list[list[object]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
    return path


def test_cli_invalid_rows(tmp_path: Path, capsys, shop_schema_path: Path):
    assert main(["generate", str(shop_schema_path), "-n", "nope"]) == 1
    assert "invalid --rows" in capsys.readouterr().err
    assert main(["generate", str(shop_schema_path), "-n", "=5"]) == 1
    assert main(["generate", str(shop_schema_path), "-n", "t=nope"]) == 1


def test_cli_generate_json_and_parquet(tmp_path: Path, shop_schema_path: Path):
    dest = tmp_path / "tables"
    assert main(["generate", str(shop_schema_path), "-o", str(dest), "-f", "jsonl", "-n", "2"]) == 0
    assert (dest / "customers.jsonl").exists()
    parquet_dir = tmp_path / "pq"
    assert (
        main(
            ["generate", str(shop_schema_path), "-o", str(parquet_dir), "-f", "parquet", "-n", "2"]
        )
        == 0
    )
    assert (parquet_dir / "customers.parquet").exists()
    one = tmp_path / "one.yaml"
    one.write_text("tables:\n  t:\n    rows: 1\n    fields:\n      id: {type: id}\n")
    out = tmp_path / "single.json"
    assert main(["generate", str(one), "-o", str(out)]) == 0
    assert out.exists()


def test_schema_validation_errors():
    with pytest.raises(RelSeedError, match="const requires a value"):
        load_schema({"tables": {"t": {"fields": {"c": {"type": "const"}}}}})
    with pytest.raises(RelSeedError, match="weights"):
        load_schema(
            {
                "tables": {
                    "t": {"fields": {"c": {"type": "enum", "values": ["a"], "weights": [1, 2]}}}
                }
            }
        )
    with pytest.raises(RelSeedError, match="step"):
        load_schema({"tables": {"t": {"fields": {"id": {"type": "id", "step": 0}}}}})
    with pytest.raises(RelSeedError, match="precision"):
        load_schema({"tables": {"t": {"fields": {"n": {"type": "float", "precision": 99}}}}})
    with pytest.raises(RelSeedError, match="p_true"):
        load_schema({"tables": {"t": {"fields": {"b": {"type": "bool", "p_true": 2}}}}})
    with pytest.raises(RelSeedError, match="min_length"):
        load_schema(
            {
                "tables": {
                    "t": {"fields": {"s": {"type": "string", "min_length": 9, "max_length": 2}}}
                }
            }
        )
    with pytest.raises(RelSeedError, match="rows must be an integer"):
        load_schema({"tables": {"t": {"rows": "many", "fields": {"id": "id"}}}})
    with pytest.raises(RelSeedError, match="version"):
        load_schema({"version": "x", "tables": {"t": {"fields": {"id": "id"}}}})
    with pytest.raises(RelSeedError, match="fk requires"):
        load_schema({"tables": {"t": {"fields": {"r": {"type": "fk"}}}}})


def test_invalid_json_schema(tmp_path: Path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")
    with pytest.raises(RelSeedError, match="JSON"):
        load_schema(path)


def test_profile_name_hints(tmp_path: Path):
    path = _write_csv(
        tmp_path / "people.csv",
        [
            "first_name",
            "last_name",
            "company",
            "website",
            "ip_address",
            "postal_code",
            "street",
            "country",
            "uuid",
        ],
        [
            [
                "Ada",
                "Lee",
                "Example Labs",
                "https://contoso.example/x",
                "192.0.2.9",
                "00012",
                "10 Oak Street",
                "Canada",
                "11111111-1111-4111-8111-111111111111",
            ],
            [
                "Sam",
                "Kim",
                "Sample Works",
                "https://contoso.example/y",
                "203.0.113.4",
                "00018",
                "20 Pine Road",
                "Japan",
                "22222222-2222-4222-8222-222222222222",
            ],
        ],
    )
    fields = profile_csv(path).tables[0].field_map()
    assert fields["first_name"].type == "first_name"
    assert fields["last_name"].type == "last_name"
    assert fields["company"].type == "company"
    assert fields["website"].type == "url"
    assert fields["ip_address"].type == "ipv4"
    assert fields["postal_code"].type == "zip"
    assert fields["street"].type == "street"
    assert fields["country"].type == "country"
    text = dump_schema(profile_csv(path))
    assert "Ada" not in text
    assert "contoso.example" not in text


def test_profile_text_and_bool_words(tmp_path: Path):
    long = "alpha " * 20
    path = _write_csv(
        tmp_path / "notes.csv",
        ["id", "active", "body"],
        [[1, "yes", long], [2, "no", long + " beta"]],
    )
    fields = profile_csv(path).tables[0].field_map()
    assert fields["active"].type == "bool"
    assert fields["body"].type == "text"


def test_write_parquet_error_message(tmp_path: Path, monkeypatch):

    def boom(*_args, **_kwargs):
        raise ImportError("no pyarrow")

    monkeypatch.setitem(__import__("sys").modules, "pyarrow", None)
    # Force the import inside write_parquet to fail by shadowing
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("pyarrow"):
            raise ImportError("hidden")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(RelSeedError, match="relseed\\[parquet\\]"):
        write_parquet(tmp_path / "x.parquet", [{"id": 1}], ["id"])


def test_float_and_string_types_generate():
    tables = generate(
        {
            "tables": {
                "t": {
                    "rows": 4,
                    "fields": {
                        "f": {"type": "float", "min": 1, "max": 2, "precision": 3},
                        "s": {"type": "string", "min_length": 4, "max_length": 8},
                        "same": {"type": "int", "min": 5, "max": 5},
                    },
                }
            }
        },
        seed=8,
    )
    assert all(1 <= r["f"] <= 2 for r in tables["t"])
    assert all(4 <= len(r["s"]) <= 8 for r in tables["t"])
    assert all(r["same"] == 5 for r in tables["t"])
