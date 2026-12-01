"""Relseed: privacy-safe synthetic test data for QA and data engineering."""

from relseed.check import LeakReport, leak_check
from relseed.errors import RelSeedError
from relseed.generate import generate
from relseed.profile import profile_csv, profile_path
from relseed.schema import Schema, dump_schema, load_schema

__version__ = "0.1.0"
__all__ = [
    "LeakReport",
    "RelSeedError",
    "Schema",
    "__version__",
    "dump_schema",
    "generate",
    "leak_check",
    "load_schema",
    "profile_csv",
    "profile_path",
]
