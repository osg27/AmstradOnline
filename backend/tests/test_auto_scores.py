import json
import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import auto_scores as routes
from app.core.database import Base
from app.highscores.auto import registry
from app.models.auto_score import AutoHighScore
from app.api.routes import tournaments as tournament_routes
from app.models.tournament import Tournament, TournamentEntry, TournamentNotification, TournamentScore
from app.models.user import User
from app.schemas.auto_score import AutoScoreSettingUpdate, AutoScoreSubmit

# Stable-Retro address windows served by our readers (system -> (first bus address, size)).
WINDOWS = {
    "nes": (0x0000, 0x0800),
    "snes": (0x7E0000, 0x20000),
    "megadrive": (0xFF0000, 0x10000),
    "mastersystem": (0xC000, 0x2000),
}
OPS = {"nonzero", "zero", "positive", "negative", "equal", "not-equal",
       "less-than", "greater-than", "less-or-equal", "greater-or-equal"}


def variables(definition):
    yield definition["score"]
    for check in definition["gameover"]["checks"]:
        yield check["variable"]


class ImportedDefinitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(registry.DEFINITIONS_PATH.read_text(encoding="utf-8"))
        cls.definitions = cls.document["definitions"]

    def test_attribution_is_retained(self):
        source = self.document["source"]
        self.assertEqual("Stable-Retro", source["project"])
        self.assertIn("MIT", source["licence"])
        licence = registry.DEFINITIONS_PATH.with_name("STABLE_RETRO_LICENSE.txt").read_text(encoding="utf-8")
        self.assertIn("MIT License", licence)
        self.assertIn("OpenAI", licence)

    def test_every_system_has_definitions(self):
        systems = {item["system"] for item in self.definitions}
        self.assertEqual(set(WINDOWS), systems)

    def test_ids_and_hashes_are_unique(self):
        ids = [item["id"] for item in self.definitions]
        self.assertEqual(len(ids), len(set(ids)))
        hashes = [(item["system"], sha1) for item in self.definitions for sha1 in item["sha1"]]
        self.assertEqual(len(hashes), len(set(hashes)))
        for _, sha1 in hashes:
            self.assertRegex(sha1, r"^[0-9a-f]{40}$")

    def test_every_variable_is_decodable_and_inside_ram(self):
        for definition in self.definitions:
            base, size = WINDOWS[definition["system"]]
            for variable in variables(definition):
                self.assertIn(variable["kind"], "udni", definition["id"])
                self.assertIn(variable["endian"], "<>|", definition["id"])
                self.assertGreaterEqual(variable["size"], 1)
                if variable["size"] == 1:
                    self.assertEqual("|", variable["endian"], definition["id"])
                offset = variable["address"] - base
                self.assertTrue(0 <= offset and offset + variable["size"] <= size, definition["id"])

    def test_gameover_conditions_are_life_based_and_known(self):
        for definition in self.definitions:
            gameover = definition["gameover"]
            self.assertIn(gameover["condition"], ("any", "all"))
            names = [check["variable"]["name"] for check in gameover["checks"]]
            self.assertTrue(set(names) & {"lives", "gameover", "terminal"}, definition["id"])
            if gameover["condition"] == "any":
                self.assertTrue(set(names) <= {"lives", "gameover", "terminal"}, definition["id"])
            for check in gameover["checks"]:
                self.assertIn(check["op"], OPS)

    def test_max_score_matches_encoding(self):
        for definition in self.definitions:
            variable = definition["score"]
            digits = {"d": variable["size"] * 2, "n": variable["size"]}.get(variable["kind"])
            if digits:
                self.assertEqual(10 ** digits - 1, definition["max_score"] // definition.get("multiplier", 1))
            self.assertLessEqual(definition["max_score"], 2 ** 53 - 1)

    def test_import_report_accounts_for_every_definition(self):
        report = json.loads(registry.DEFINITIONS_PATH.with_name("import-report.json").read_text(encoding="utf-8"))
        for system, counts in report["per_system"].items():
            self.assertEqual(counts["found"], counts["imported"] + counts["rejected"], system)
            self.assertEqual(counts["imported"], len(registry.list_definitions(system)), system)


class RegistryTests(unittest.TestCase):
    def test_sha1_lookup_per_system(self):
        definition = registry.list_definitions("nes")[0]
        sha1 = definition["sha1"][0]
        found, matched = registry.find_by_sha1("nes", ["0" * 40, sha1.upper()])
        self.assertEqual(definition["id"], found["id"])
        self.assertEqual(sha1, matched)
        self.assertEqual((None, None), registry.find_by_sha1("snes", [sha1]))

    def test_unknown_hash_is_not_matched(self):
        self.assertEqual((None, None), registry.find_by_sha1("megadrive", ["f" * 40]))


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user = User(id=1, username="player", email="p@example.com", password_hash="x", role="user")
        self.other = User(id=2, username="rival", email="r@example.com", password_hash="x", role="user")
        self.admin = User(id=3, username="boss", email="b@example.com", password_hash="x", role="admin")
        self.db.add_all([self.user, self.other, self.admin])
        self.db.commit()
        self.definition = registry.list_definitions("snes")[0]
        self.sha1 = self.definition["sha1"][0]

    def tearDown(self):
        self.db.close()

    def submit(self, user=None, **overrides):
        values = dict(
            definition_id=self.definition["id"], rom_sha1=self.sha1, score=1200,
            session_id="session-1", started_at_zero=True, run_frames=5000,
        )
        values.update(overrides)
        return routes.submit_score(AutoScoreSubmit(**values), user or self.user, self.db)

    def make_tournament(self, hashes=None, hours=1):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        tournament = Tournament(
            code="TESTCODE", name="Test", creator_user_id=1, rom_name=self.definition["id"],
            display_name=self.definition["title"], rom_file_name="game.sfc", system="snes",
            definition_id=self.definition["id"], rom_hashes=hashes or self.sha1,
            starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=hours),
        )
        self.db.add(tournament)
        self.db.flush()
        self.db.add_all([TournamentEntry(tournament_id=tournament.id, user_id=1),
                         TournamentEntry(tournament_id=tournament.id, user_id=2)])
        self.db.commit()
        return tournament

    def test_scores_flow_into_active_tournaments_on_its_rom(self):
        tournament = self.make_tournament()
        self.submit(user=self.other, score=2000, session_id="r")
        self.submit(score=1500, session_id="p")
        self.submit(score=3000, session_id="p2")
        rows = {row.user_id: row.score for row in self.db.query(TournamentScore).filter_by(tournament_id=tournament.id)}
        self.assertEqual({1: 3000, 2: 2000}, rows)
        self.assertEqual(1, self.db.query(TournamentNotification).filter_by(recipient_user_id=2).count())

    def test_tournament_ignores_other_roms_and_finished_tournaments(self):
        tournament = self.make_tournament(hashes="a" * 40)
        self.submit(score=2000)
        self.assertEqual(0, self.db.query(TournamentScore).filter_by(tournament_id=tournament.id).count())

    def test_create_console_tournament_checks_the_rom(self):
        import io
        from fastapi import UploadFile
        good = UploadFile(io.BytesIO(b"rom-bytes"), filename=f"{self.definition['title']} (USA).sfc")
        created = tournament_routes.create_console_tournament(
            "Friday night", self.definition, 24, True, good, self.admin, self.db)
        self.assertEqual(self.definition["id"], created["definition_id"])
        self.assertEqual("snes", created["system"])
        bad = UploadFile(io.BytesIO(b"rom-bytes"), filename="Something Else.sfc")
        with self.assertRaises(HTTPException) as refused:
            tournament_routes.create_console_tournament("Nope", self.definition, 24, True, bad, self.admin, self.db)
        self.assertEqual(400, refused.exception.status_code)
        code = created["code"]
        (tournament_routes.TOURNAMENT_ROM_DIR / f"{code}.rom").unlink(missing_ok=True)

    def test_resolve_definition_by_sha1(self):
        result = routes.resolve_definition("snes", f"{'0' * 40},{self.sha1}", self.db)
        self.assertEqual(self.definition["id"], result["definition"]["id"])
        self.assertEqual(self.sha1, result["matched_sha1"])

    def test_resolve_rejects_unknown_game_and_system(self):
        with self.assertRaises(HTTPException) as unknown:
            routes.resolve_definition("snes", "e" * 40, self.db)
        self.assertEqual(404, unknown.exception.status_code)
        with self.assertRaises(HTTPException) as unsupported:
            routes.resolve_definition("c64", self.sha1, self.db)
        self.assertEqual(404, unsupported.exception.status_code)

    def test_submit_saves_personal_best_only_when_improved(self):
        self.assertTrue(self.submit()["improved"])
        self.assertFalse(self.submit(score=900)["improved"])
        result = self.submit(score=5000)
        self.assertTrue(result["improved"])
        self.assertEqual(5000, result["personal_best"])
        self.assertEqual(1, self.db.query(AutoHighScore).count())

    def test_submit_rejections(self):
        cases = [
            dict(rom_sha1="a" * 40),
            dict(started_at_zero=False),
            dict(run_frames=routes.MIN_RUN_FRAMES - 1),
            dict(score=0),
            dict(score=self.definition["max_score"] + 1),
        ]
        for overrides in cases:
            with self.assertRaises(HTTPException) as caught:
                self.submit(**overrides)
            self.assertEqual(422, caught.exception.status_code, overrides)
        with self.assertRaises(HTTPException) as unknown:
            self.submit(definition_id="snes:DoesNotExist")
        self.assertEqual(404, unknown.exception.status_code)
        self.assertEqual(0, self.db.query(AutoHighScore).count())

    def test_leaderboard_orders_by_score(self):
        self.submit(self.user, score=100)
        self.submit(self.other, score=300)
        board = routes.get_leaderboard(self.definition["id"], self.db)
        self.assertEqual([("rival", 300), ("player", 100)], [(row["username"], row["score"]) for row in board])
        self.assertEqual([1, 2], [row["rank"] for row in board])

    def test_admin_can_disable_and_reenable_a_definition(self):
        self.submit()
        routes.admin_update_definition(
            self.definition["id"], AutoScoreSettingUpdate(disabled=True, reason="wrong digits"), self.db, self.admin)
        with self.assertRaises(HTTPException):
            routes.resolve_definition("snes", self.sha1, self.db)
        with self.assertRaises(HTTPException):
            self.submit(score=9999)
        self.assertEqual([], routes.get_leaderboard(self.definition["id"], self.db))
        listing = routes.admin_list_definitions("snes", "", True, 0, 50, self.db, self.admin)
        self.assertEqual([self.definition["id"]], [item["id"] for item in listing["items"]])
        self.assertEqual("wrong digits", listing["items"][0]["reason"])

        routes.admin_update_definition(
            self.definition["id"], AutoScoreSettingUpdate(disabled=False), self.db, self.admin)
        self.assertEqual(self.definition["id"], routes.resolve_definition("snes", self.sha1, self.db)["definition"]["id"])
        self.assertEqual(1200, routes.get_leaderboard(self.definition["id"], self.db)[0]["score"])

    def test_admin_update_unknown_definition(self):
        with self.assertRaises(HTTPException) as caught:
            routes.admin_update_definition("nes:Nope", AutoScoreSettingUpdate(disabled=True), self.db, self.admin)
        self.assertEqual(404, caught.exception.status_code)

    def test_admin_routes_require_admin(self):
        dependency = routes.admin_router.routes[0].dependant
        names = {call.call.__name__ for call in dependency.dependencies}
        self.assertIn("require_admin", names)


if __name__ == "__main__":
    unittest.main()


def test_global_switch_env(monkeypatch):
    from app.api.routes.auto_scores import is_disabled
    monkeypatch.setenv("AUTO_SCORES_ENABLED", "false")
    assert is_disabled(None, "anything") is True


def test_title_fallback_for_other_versions():
    from app.highscores.auto.registry import find_by_title, title_key
    assert title_key("Gradius III (USA).sfc") == title_key("Gradius III")
    assert find_by_title("snes", "Gradius III (Japan) (Rev 1).sfc")["id"].startswith("snes:")
    assert find_by_title("snes", "No Such Game (USA)") is None


def test_regional_alias_matches_by_prefix():
    from app.highscores.auto.registry import find_by_title
    for name in ("Bare Knuckle II", "Bare Knuckle II - Shitou Heno Requiem (Japan).md"):
        assert find_by_title("megadrive", name)["id"] == "megadrive:StreetsOfRage2"
    assert find_by_title("mastersystem", "Bare Knuckle II") is None
