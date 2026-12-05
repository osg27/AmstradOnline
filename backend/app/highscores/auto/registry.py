"""Automatic score definitions imported from Stable-Retro (see scripts/import-stable-retro.py).

Definitions are read-only data shipped with the app. Whether a definition is
currently switched on is an administrator setting stored in the database.
"""
import json
from functools import lru_cache
from pathlib import Path

DEFINITIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "auto_scores" / "definitions.json"
SUPPORTED_SYSTEMS = ("nes", "snes", "megadrive", "mastersystem")
MAX_SHA1_CANDIDATES = 8


@lru_cache(maxsize=1)
def _load():
    try:
        document = json.loads(DEFINITIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}, {}
    by_id, by_sha1 = {}, {}
    for definition in document.get("definitions", []):
        by_id[definition["id"]] = definition
        for sha1 in definition["sha1"]:
            by_sha1[(definition["system"], sha1)] = definition
    return by_id, by_sha1, document.get("source", {})


def get_definition(definition_id):
    return _load()[0].get(definition_id)


def find_by_sha1(system, candidates):
    """First definition matching any candidate SHA-1 (full file, headerless variants)."""
    by_sha1 = _load()[1]
    for sha1 in candidates[:MAX_SHA1_CANDIDATES]:
        match = by_sha1.get((system, sha1.lower()))
        if match:
            return match, sha1.lower()
    return None, None


def list_definitions(system=None):
    items = _load()[0].values()
    return [item for item in items if system is None or item["system"] == system]


def attribution():
    return _load()[2]


def reload_definitions():
    _load.cache_clear()
