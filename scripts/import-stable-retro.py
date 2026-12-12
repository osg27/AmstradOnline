#!/usr/bin/env python3
"""Convert Stable-Retro game integrations into Old Style Gaming score definitions.

Usage:
    python scripts/import-stable-retro.py --source <Stable-Retro checkout> \
        [--output backend/app/data/auto_scores]

Only data.json, scenario.json and rom.sha are read. No ROMs, save states, Lua or
emulator cores are copied. The output is deterministic, so rerunning against the
same checkout produces identical files.

Source data: https://github.com/Farama-Foundation/Stable-Retro (MIT, Copyright (c)
2017-2018 OpenAI). The upstream licence text is copied to STABLE_RETRO_LICENSE.txt.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

FORMAT_VERSION = 1

# Stable-Retro folder suffix -> our system id, with the address window our
# in-browser memory readers can serve. 'base' is the Stable-Retro bus address of
# the first byte; 'size' is the length of the readable window.
SYSTEMS = {
    "Nes": {"id": "nes", "base": 0x0000, "size": 0x0800},
    "Snes": {"id": "snes", "base": 0x7E0000, "size": 0x20000},
    "Genesis": {"id": "megadrive", "base": 0xFF0000, "size": 0x10000},
    "Sms": {"id": "mastersystem", "base": 0xC000, "size": 0x2000},
}
TIERS = ("stable", "experimental")  # 'contrib' holds ROM-delta hacks, never imported
LIFE_VARIABLES = {"lives", "gameover", "terminal"}
OPS = {
    "nonzero", "zero", "positive", "negative", "equal", "not-equal",
    "less-than", "greater-than", "less-or-equal", "greater-or-equal",
}
TYPE_RE = re.compile(r"^([<>|]?)([udni])(\d+)$")
SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
MAX_DIGITS = 15  # keeps every value exactly representable as a JS number


# Games whose memory holds the score divided by a factor (the screen appends zeros).
# Altered Beast shows hundreds; the Mega Drive Sonic games store the score / 10.
SCORE_MULTIPLIERS = {
    "megadrive:AlteredBeast": 100,
    "megadrive:SonicTheHedgehog": 10,
    "megadrive:SonicTheHedgehog2": 10,
    "megadrive:SonicTheHedgehog3": 10,
    "megadrive:SonicAndKnuckles": 10,
    "megadrive:SonicAndKnuckles3": 10,
    # Score RAM holds score/10; the trailing 0 on screen is drawn, not stored.
    "megadrive:ThunderForceIV": 10,
}
# Other names a game is known by (regional titles); matched as a prefix of the library or file name.
TITLE_ALIASES = {"megadrive:StreetsOfRage2": ["Bare Knuckle II"]}


def parse_type(text):
    """Return a normalised variable type or raise ValueError with a reason."""
    match = TYPE_RE.match(text or "")
    if not match:
        raise ValueError("unsupported-type")
    endian, kind, size = match.group(1), match.group(2), int(match.group(3))
    if size < 1:
        raise ValueError("unsupported-type")
    if size == 1:
        endian = "|"
    elif endian not in ("<", ">"):
        raise ValueError("unsupported-type")  # '=' / '|' with size > 1
    if kind in "ui" and size > 4:
        raise ValueError("unsupported-type")
    if kind == "d" and size * 2 > MAX_DIGITS:
        raise ValueError("score-too-wide")
    if kind == "n" and size > MAX_DIGITS:
        raise ValueError("score-too-wide")
    return {"endian": endian, "kind": kind, "size": size}


def max_value(variable):
    kind, size = variable["kind"], variable["size"]
    if kind == "u":
        return 2 ** (8 * size) - 1
    if kind == "i":
        return 2 ** (8 * size - 1) - 1
    if kind == "d":
        return 10 ** (2 * size) - 1
    return 10 ** size - 1


def build_variable(name, info, system):
    entry = info.get(name)
    if not isinstance(entry, dict) or not isinstance(entry.get("address"), int):
        raise ValueError("missing-variable")
    var = parse_type(entry.get("type"))
    address = entry["address"]
    offset = address - system["base"]
    if offset < 0 or offset + var["size"] > system["size"]:
        raise ValueError("address-outside-ram")
    return {"name": name, "address": address, **var}


def humanise(base):
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base)
    text = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", text)
    text = re.sub(r"(?<=\d)(?=[A-Z][a-z])", " ", text)
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def convert(folder, system_key):
    """Return (definition, None) or (None, rejection_reason)."""
    system = SYSTEMS[system_key]
    data = load_json(folder / "data.json")
    scenario = load_json(folder / "scenario.json")
    if not isinstance(data, dict) or not isinstance(data.get("info"), dict):
        return None, "invalid-data-json"
    info = data["info"]

    hashes = []
    try:
        for line in (folder / "rom.sha").read_text(encoding="utf-8").splitlines():
            line = line.strip().lower()
            if line:
                hashes.append(line)
    except OSError:
        pass
    if not hashes or any(not SHA1_RE.match(item) for item in hashes):
        return None, "no-rom-hash"

    if not isinstance(scenario, dict):
        return None, "no-scenario"
    done = scenario.get("done")
    if not isinstance(done, dict) or not done.get("variables"):
        return None, "no-gameover-variables"
    if done.get("script"):
        return None, "custom-lua-gameover"

    if "score" not in info:
        digit_split = any(re.fullmatch(r"score\d+", key) for key in info)
        return None, "digit-split-score" if digit_split else "no-primary-score"
    try:
        score = build_variable("score", info, system)
    except ValueError as exc:
        return None, f"score-{exc}"

    condition = done.get("condition") or "any"
    if condition not in ("any", "all"):
        return None, "unsupported-done-condition"
    checks = []
    for name, spec in done["variables"].items():
        if not isinstance(spec, dict) or spec.get("op") not in OPS:
            return None, "unsupported-done-operator"
        if spec.get("measurement", "absolute") != "absolute":
            return None, "unsupported-done-measurement"
        reference = spec.get("reference", 0)
        if not isinstance(reference, int):
            return None, "unsupported-done-operator"
        try:
            variable = build_variable(name, info, system)
        except ValueError as exc:
            return None, f"gameover-{exc}"
        checks.append({"variable": variable, "op": spec["op"], "reference": reference})
    life_based = [check["variable"]["name"] in LIFE_VARIABLES for check in checks]
    # With 'any', one non-life variable (health, time, round wins) can fire mid-game.
    # With 'all', extra conjuncts only make the condition stricter.
    if not any(life_based) or (condition == "any" and not all(life_based)):
        return None, "gameover-not-life-based"

    base_name = re.sub(r"-(?:%s)(?:-v\d+)?$" % "|".join(SYSTEMS), "", folder.name)
    definition = {
        "id": f"{system['id']}:{base_name}",
        "system": system["id"],
        "title": humanise(base_name),
        "source": folder.name,
        "sha1": sorted(set(hashes)),
        "score": score,
        "max_score": max_value(score),
        "gameover": {"condition": condition, "checks": checks},
    }
    return definition, None


def source_commit(source):
    try:
        return subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, type=Path, help="Stable-Retro checkout")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "backend/app/data/auto_scores")
    args = parser.parse_args()

    data_root = args.source / "stable_retro" / "data"
    if not data_root.is_dir():
        sys.exit(f"No stable_retro/data directory under {args.source}")

    definitions, rejected = [], []
    seen_ids, seen_hashes = {}, {}
    counts = defaultdict(Counter)
    for tier in TIERS:
        tier_dir = data_root / tier
        if not tier_dir.is_dir():
            continue
        for folder in sorted(tier_dir.iterdir(), key=lambda item: item.name):
            if not folder.is_dir():
                continue
            suffix = re.search(r"-(%s)(?:-v\d+)?$" % "|".join(SYSTEMS), folder.name)
            if not suffix:
                continue  # unsupported system
            system_key = suffix.group(1)
            system_id = SYSTEMS[system_key]["id"]
            counts[system_id]["found"] += 1
            definition, reason = convert(folder, system_key)
            if definition:
                if definition["id"] in seen_ids:
                    definition, reason = None, "duplicate-game"
                else:
                    clash = [item for item in definition["sha1"] if item in seen_hashes]
                    if clash:
                        definition, reason = None, "duplicate-rom-hash"
            if definition:
                seen_ids[definition["id"]] = tier
                for item in definition["sha1"]:
                    seen_hashes[item] = definition["id"]
                definition["tier"] = tier
                if definition["id"] in TITLE_ALIASES:
                    definition["aliases"] = TITLE_ALIASES[definition["id"]]
                factor = SCORE_MULTIPLIERS.get(definition["id"])
                if factor:
                    definition["multiplier"] = factor
                    definition["max_score"] *= factor
                definitions.append(definition)
                counts[system_id]["imported"] += 1
            else:
                rejected.append({"source": folder.name, "tier": tier, "system": system_id, "reason": reason})
                counts[system_id]["rejected"] += 1
                counts[system_id]["reason:" + reason] += 1

    definitions.sort(key=lambda item: item["id"])
    rejected.sort(key=lambda item: (item["system"], item["source"]))
    args.output.mkdir(parents=True, exist_ok=True)
    commit = source_commit(args.source)
    document = {
        "format": FORMAT_VERSION,
        "generator": "scripts/import-stable-retro.py",
        "source": {
            "project": "Stable-Retro",
            "url": "https://github.com/Farama-Foundation/Stable-Retro",
            "commit": commit,
            "licence": "MIT, Copyright (c) 2017-2018 OpenAI",
        },
        "definitions": definitions,
    }
    (args.output / "definitions.json").write_text(
        json.dumps(document, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    report = {
        "source_commit": commit,
        "per_system": {system: dict(sorted(counter.items())) for system, counter in sorted(counts.items())},
        "rejected": rejected,
    }
    (args.output / "import-report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    licence = args.source / "LICENSE"
    if licence.is_file():
        shutil.copyfile(licence, args.output / "STABLE_RETRO_LICENSE.txt")

    print(f"Imported {len(definitions)} definitions, rejected {len(rejected)}")
    for system, counter in sorted(counts.items()):
        print(f"  {system}: found {counter['found']}, imported {counter['imported']}, rejected {counter['rejected']}")
        for key, value in sorted(counter.items()):
            if key.startswith("reason:"):
                print(f"      {value:4d}  {key[7:]}")


if __name__ == "__main__":
    main()
