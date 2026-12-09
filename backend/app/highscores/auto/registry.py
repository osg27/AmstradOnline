"""Automatic score definitions imported from Stable-Retro (see scripts/import-stable-retro.py).

Definitions are read-only data shipped with the app. Whether a definition is
currently switched on is an administrator setting stored in the database.
"""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

DEFINITIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "auto_scores" / "definitions.json"
SUPPORTED_SYSTEMS = ("nes", "snes", "megadrive", "mastersystem")
MAX_SHA1_CANDIDATES = 8


_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
_EXTENSION = re.compile(r"\.(?:nes|sfc|smc|md|gen|smd|bin|sms|zip|7z)$", re.I)
_FROM_LIBRARY = re.compile(r"^(.*?\.(?:nes|sfc|smc|md|gen|smd|bin|sms|zip|7z))\s+from\s+.*$", re.I)


def title_key(title):
    """Loose title key shared with the frontend (features/autoScores/libraryMatch.js)."""
    text = _FROM_LIBRARY.sub(lambda match: match.group(1), str(title or "").strip())  # room title: "<file>.md from <library name>"
    text = _EXTENSION.sub("", text).lower()
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text).replace("&", " and ")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    return "".join(_ROMAN.get(word, word) for word in words if word != "the")


@lru_cache(maxsize=1)
def _load():
    try:
        document = json.loads(DEFINITIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}, {}
    by_id, by_sha1, by_title = {}, {}, {}
    aliases = []
    for definition in document.get("definitions", []):
        by_id[definition["id"]] = definition
        by_title.setdefault((definition["system"], title_key(definition["title"])), definition)
        for alias in definition.get("aliases", []):
            aliases.append((definition["system"], title_key(alias), definition))
        for sha1 in definition["sha1"]:
            by_sha1[(definition["system"], sha1)] = definition
    return by_id, by_sha1, document.get("source", {}), by_title, aliases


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


def rom_sha1_candidates(system, data):
    """Same variants the browser tries (features/autoScores/sha1.js): headerless NES, as supplied, headerless SNES."""
    variants = []
    if system == "nes" and len(data) > 16 and data[:4] == b"NES":
        variants.append(data[16:])
    variants.append(data)
    if system == "snes" and len(data) % 1024 == 512:
        variants.append(data[512:])
    hashes = []
    for variant in variants:
        digest = hashlib.sha1(variant).hexdigest()
        if digest not in hashes:
            hashes.append(digest)
    return hashes


def find_by_title(system, title):
    """Fallback for other versions of a game whose ROM hash is not in the definitions."""
    key = title_key(title)
    if not key:
        return None
    exact = _load()[3].get((system, key))
    if exact:
        return exact
    # Regional names ("Bare Knuckle II - ...") match as a prefix of the file name.
    return next((definition for alias_system, alias_key, definition in _load()[4]
                 if alias_system == system and alias_key and key.startswith(alias_key)), None)


def list_definitions(system=None):
    items = _load()[0].values()
    return [item for item in items if system is None or item["system"] == system]


def attribution():
    return _load()[2]


def reload_definitions():
    _load.cache_clear()
