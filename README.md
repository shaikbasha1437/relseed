# Relseed

[![PyPI](https://img.shields.io/pypi/v/relseed)](https://pypi.org/project/relseed/)

Privacy-safe synthetic test data for QA and data engineering.

Relseed builds related tables from a YAML or JSON schema, or infers a schema from a CSV without copying personal values. Generation is deterministic when you set a seed. Emails always use reserved `example.com` domains, phone numbers stay in the fictional 555-01xx style range, and a leak check flags output that matches a source row or looks like real PII.

[Try the in-browser demo](https://shaikbasha1437.github.io/relseed/) · [Example schema](examples/shop.yaml)

## Install

Python 3.9 or newer is required.

```sh
pip install relseed
pip install "relseed[parquet]"   # optional Parquet support
```

To install from the repository instead:

```sh
pip install git+https://github.com/shaikbasha1437/relseed.git
```

From a checkout:

```sh
pip install -e ".[test]"
```

## Quick start

```sh
relseed generate examples/shop.yaml -o data/ --seed 42
relseed check data/
```

That writes `customers.csv`, `products.csv`, `orders.csv` and `order_items.csv`. Foreign keys in the child tables always point at a row that was generated in the parent.

```sh
# Infer a schema from a CSV (or a directory of CSVs) without copying emails, phones or names
relseed profile path/to/customers.csv -o customers.schema.yaml

# Compare generated rows against the file they were profiled from
relseed generate customers.schema.yaml -o synthetic.csv --seed 1
relseed check synthetic.csv --against path/to/customers.csv
```

## A small schema

```yaml
version: 1
seed: 42
tables:
  customers:
    rows: 8
    fields:
      id:
        type: id
      name:
        type: name
      email:
        type: email
        unique: true
      phone:
        type: phone
        nullable: 0.125
      status:
        type: enum
        values: [active, paused, closed]
        weights: [0.7, 0.2, 0.1]
      signup_date:
        type: date
        min: 2022-01-01
        max: 2026-11-30
  orders:
    rows: 12
    fields:
      id:
        type: id
      customer_id:
        type: fk
        table: customers
        field: id
      total:
        type: decimal
        min: 9.99
        max: 249.99
        precision: 2
```

With `--seed 42`, the first three customer rows from `examples/shop.yaml` are:

```
id  name           email                          phone            status  signup_date
--  -------------  -----------------------------  ---------------  ------  -----------
1   Amira Shah     amira.shah7694@example.org     +1-555-013-7165  closed  2022-11-07
2   Hana Kowalski  hana.kowalski9227@example.org  +1-555-018-0460  closed  2025-09-06
3   Amir Walker    amir.walker6203@example.org    +1-555-017-5211  paused  2022-01-18
```

When a `name`, `first_name` or `last_name` column is generated before `email` in the same table, the mailbox is derived from that name and still lands on a reserved domain.

## Command line

| Command | What it does |
| --- | --- |
| `relseed generate SCHEMA -o DIR` | Write one file per table. `--format` can be `csv` (default for a directory), `jsonl`, `sql` or `parquet`. |
| `relseed generate SCHEMA -n 100 -n orders=500` | Override row counts. A bare integer applies to every table; `TABLE=N` overrides one table. |
| `relseed generate SCHEMA --seed 1 --check` | Override the schema seed and fail if the leak check finds a problem. |
| `relseed profile FILE.csv -o schema.yaml` | Infer types, ranges, null rates and category weights. Personal values are not copied into the schema. |
| `relseed profile DIR/` | Profile every CSV in a directory and wire `customer_id` to `customers.id` when both are present. |
| `relseed check DIR --against SOURCE` | Flag identical rows, overlapping emails or phones, and real-looking PII patterns. `--format json` prints a machine-readable report. |

`--help` on each subcommand lists the flags. Standard input is accepted as `relseed generate -`.

## Python API

```python
from relseed import generate, leak_check, load_schema, profile_path

schema = load_schema("examples/shop.yaml")
tables = generate(schema, seed=42, rows={"customers": 20, "orders": 50})
report = leak_check(tables)
assert report.ok

inferred = profile_path("data/")          # a CSV file, or a directory of them
more = generate(inferred, seed=1)
```

## Field types

| Type | Notes |
| --- | --- |
| `id` | Monotonic integer. Optional `start` and `step`. |
| `uuid` | Version-4 UUID, deterministic from the seed. |
| `bool` | Optional `p_true` (default 0.5). |
| `int`, `float`, `decimal` | `min`, `max`. `decimal` and `float` accept `precision`. |
| `enum` | `values`, optional `weights`. |
| `name`, `first_name`, `last_name` | Invented from a built-in word list. |
| `email` | Always `@example.com`, `@example.org` or `@example.net`. |
| `phone` | `+1-555-01X-XXXX` (555-01xx style). `format` can be `e164` (default), `national`, `dash` or `digits`. |
| `date`, `datetime` | ISO values. Optional `min`, `max`, and `format` as a `strftime` pattern. |
| `string`, `text` | Invented words. Optional `min_length`, `max_length`. |
| `company`, `street`, `city`, `state`, `state_abbr`, `country`, `zip`, `address` | Invented places and firms. ZIP codes use the unused 00001–00499 range. |
| `url` | `https://example.com/...` |
| `ipv4` | Documentation ranges `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`. |
| `const` | Requires `value`. |
| `fk` | Requires `table` and `field`. Parents are generated first. Self-references and cycles are rejected. |

Shared field options: `unique`, and `nullable` as a probability (`0.1`) or a percent (`10`).

A field can also be written as a bare type name: `id: id`.

## How profiling stays safe

`relseed profile` looks at column names and value shapes to choose a type. It records ranges, null rates, uniqueness and, for short categorical columns such as a status flag, the observed tokens and weights.

It does not write source emails, phone numbers, person names, addresses or free text into the schema. Those columns become a typed generator (`email`, `phone`, `name`, and so on) so a later `generate` invents fresh values.

## Leak check

`relseed check` reports:

- exact row matches against a source file or directory (every non-empty cell equal)
- identifying-value overlaps (email, phone or name columns, or values that look like them)
- emails whose domain is not reserved (`example.com`, `example.org`, `example.net`, `example.edu`, and the `.test` / `.invalid` / `.localhost` / `.example` names)
- NANP phone numbers that are not in the fictional 555-01xx style range (unassigned area code 555 with a 01x exchange, or exchange 555 with station 0100–0199)
- Social Security numbers that are not in an unissued range
- Luhn-valid payment-card numbers that are not a well-known test card
- IPv4 addresses outside private, loopback and documentation ranges

The command exits `1` when anything is found, `0` when the report is clean.

## Determinism

The same schema, seed and row counts always produce the same rows. Each table has its own derived seed, so changing the row count of one table does not reshuffle the others. Adding, removing or reordering fields inside a table will change that table's output.

## Development

```sh
pip install -e ".[test]"
ruff check src tests
ruff format src tests
pytest
```

The test suite includes a hygiene scan that fails the build if forbidden wording, series numbering, or secret-shaped tokens appear in the tree.

## License

MIT © Basha Shaik
