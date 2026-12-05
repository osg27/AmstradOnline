import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("import-stable-retro.py")
spec = importlib.util.spec_from_file_location("import_stable_retro", SCRIPT)
importer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(importer)

SHA = "a" * 40


def make_game(root, name, data, scenario, sha=SHA):
    folder = Path(root) / name
    folder.mkdir()
    (folder / "data.json").write_text(json.dumps({"info": data}))
    if scenario is not None:
        (folder / "scenario.json").write_text(json.dumps(scenario))
    if sha:
        (folder / "rom.sha").write_text(sha + "\n")
    return folder


def lives_done(op="zero", reference=None):
    spec = {"op": op}
    if reference is not None:
        spec["reference"] = reference
    return {"done": {"variables": {"lives": spec}}}


class TypeParsingTests(unittest.TestCase):
    def test_every_supported_encoding(self):
        cases = {
            "|u1": ("|", "u", 1), ">u2": (">", "u", 2), "<u3": ("<", "u", 3), "|i1": ("|", "i", 1),
            ">i2": (">", "i", 2), ">d4": (">", "d", 4), "<d2": ("<", "d", 2), "|d1": ("|", "d", 1),
            ">n6": (">", "n", 6), "<n8": ("<", "n", 8),
        }
        for text, (endian, kind, size) in cases.items():
            self.assertEqual({"endian": endian, "kind": kind, "size": size}, importer.parse_type(text), text)

    def test_unsupported_encodings_are_rejected(self):
        for text in ["=u2", "|u2", "<>u4", "?u4", ">q2", "u2", ">u0", ">u8", ">d8", ">n16", None, ""]:
            with self.assertRaises(ValueError, msg=str(text)):
                importer.parse_type(text)

    def test_max_values(self):
        self.assertEqual(255, importer.max_value(importer.parse_type("|u1")))
        self.assertEqual(127, importer.max_value(importer.parse_type("|i1")))
        self.assertEqual(99999999, importer.max_value(importer.parse_type(">d4")))
        self.assertEqual(999999, importer.max_value(importer.parse_type(">n6")))


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def convert(self, data, scenario, system="Nes", sha=SHA, name="Game-Nes-v0"):
        folder = make_game(self.tmp.name, name, data, scenario, sha)
        result = importer.convert(folder, system)
        folder_clean = folder
        for item in folder_clean.iterdir():
            item.unlink()
        folder_clean.rmdir()
        return result

    base = {"score": {"address": 0x427, "type": ">d4"}, "lives": {"address": 0x430, "type": "|i1"}}

    def test_imports_a_valid_game(self):
        definition, reason = self.convert(self.base, lives_done("negative"))
        self.assertIsNone(reason)
        self.assertEqual("nes:Game", definition["id"])
        self.assertEqual([SHA], definition["sha1"])
        self.assertEqual(99999999, definition["max_score"])
        self.assertEqual("negative", definition["gameover"]["checks"][0]["op"])
        self.assertEqual(0, definition["gameover"]["checks"][0]["reference"])

    def test_rejections_name_their_reason(self):
        no_score = {"lives": self.base["lives"]}
        split = {"score0": {"address": 1, "type": "|n1"}, "lives": self.base["lives"]}
        outside = {**self.base, "score": {"address": 0x900, "type": ">d4"}}
        bad_type = {**self.base, "score": {"address": 0x10, "type": "=u2"}}
        extra = {**self.base, "health": {"address": 0x440, "type": "|u1"}, "time": {"address": 0x450, "type": "|u1"}}
        cases = [
            (no_score, lives_done(), "no-primary-score"),
            (split, lives_done(), "digit-split-score"),
            (outside, lives_done(), "score-address-outside-ram"),
            (bad_type, lives_done(), "score-unsupported-type"),
            (extra, {"done": {"variables": {"health": {"op": "zero"}}}}, "gameover-not-life-based"),
            (extra, {"done": {"variables": {"lives": {"op": "zero"}, "time": {"op": "zero"}}}}, "gameover-not-life-based"),
            (self.base, {"done": {"variables": {"lives": {"op": "zero", "measurement": "delta"}}}}, "unsupported-done-measurement"),
            (self.base, {"done": {"variables": {"lives": {"op": "mystery"}}}}, "unsupported-done-operator"),
            (self.base, {"done": {"script": "lua:x"}}, "no-gameover-variables"),
            (self.base, {"done": {"variables": {"lives": {"op": "zero"}}, "script": "lua:x"}}, "custom-lua-gameover"),
            (self.base, None, "no-scenario"),
        ]
        for data, scenario, expected in cases:
            self.assertEqual((None, expected), self.convert(data, scenario), expected)
        self.assertEqual((None, "no-rom-hash"), self.convert(self.base, lives_done(), sha=None))

    def test_all_condition_may_include_non_life_variables(self):
        scenario = {"done": {"condition": "all", "variables": {"lives": {"op": "zero"}, "health": {"op": "zero"}}}}
        data = {**self.base, "health": {"address": 0x440, "type": "|u1"}}
        definition, reason = self.convert(data, scenario)
        self.assertIsNone(reason)
        self.assertEqual("all", definition["gameover"]["condition"])

    def test_system_windows(self):
        scenario = lives_done()
        snes = {"score": {"address": 0x7E0010, "type": "<d4"}, "lives": {"address": 0x7E0020, "type": "|u1"}}
        self.assertIsNone(self.convert(snes, scenario, "Snes", name="G-Snes-v0")[1])
        snes_out = {**snes, "lives": {"address": 0x7F0000 + 0x10000, "type": "|u1"}}
        self.assertEqual((None, "gameover-address-outside-ram"), self.convert(snes_out, scenario, "Snes", name="G-Snes-v0"))
        genesis = {"score": {"address": 0xFFFFFE, "type": ">d4"}, "lives": {"address": 0xFF0000, "type": "|u1"}}
        self.assertEqual((None, "score-address-outside-ram"), self.convert(genesis, scenario, "Genesis", name="G-Genesis-v0"))
        sms = {"score": {"address": 0xC010, "type": ">d2"}, "lives": {"address": 0xC020, "type": "|u1"}}
        self.assertIsNone(self.convert(sms, scenario, "Sms", name="G-Sms-v0")[1])

    def test_titles_are_readable(self):
        self.assertEqual("3 Ninjas Kick Back", importer.humanise("3NinjasKickBack"))
        self.assertEqual("Super Mario Bros", importer.humanise("SuperMarioBros"))


class ShippedDataTests(unittest.TestCase):
    def test_generated_files_match_the_importer_output_format(self):
        directory = SCRIPT.parents[1] / "backend/app/data/auto_scores"
        document = json.loads((directory / "definitions.json").read_text())
        self.assertEqual(importer.FORMAT_VERSION, document["format"])
        self.assertEqual("MIT, Copyright (c) 2017-2018 OpenAI", document["source"]["licence"])
        self.assertTrue((directory / "STABLE_RETRO_LICENSE.txt").is_file())
        self.assertGreater(len(document["definitions"]), 600)


if __name__ == "__main__":
    unittest.main()
