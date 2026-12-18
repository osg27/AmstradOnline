from sqlalchemy import inspect, text

from app.core.config import settings


def ensure_runtime_columns(engine):
    inspector = inspect(engine)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    room_columns = {column["name"] for column in inspector.get_columns("rooms")}
    table_names = set(inspector.get_table_names())

    with engine.begin() as connection:
        # Keep later schema inspections on this transaction. A second inspection
        # connection can roll back SQLite DDL on its shared in-memory connection.
        inspector = inspect(connection)
        dialect = connection.dialect.name
        timestamp_type = "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"
        false_default = "FALSE" if dialect == "postgresql" else "0"
        true_default = "TRUE" if dialect == "postgresql" else "1"

        if "last_login_at" not in user_columns:
            connection.execute(text(f"ALTER TABLE users ADD COLUMN last_login_at {timestamp_type}"))

        if "login_count" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN login_count INTEGER NOT NULL DEFAULT 0"))

        if "email_verified" not in user_columns:
            verified_default = "TRUE" if dialect == "postgresql" else "1"
            connection.execute(
                text(f"ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT {verified_default}")
            )

        if "role" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'user'"))
            if settings.ADMIN_USERNAME:
                connection.execute(
                    text("UPDATE users SET role = 'admin' WHERE LOWER(username) = LOWER(:username)"),
                    {"username": settings.ADMIN_USERNAME},
                )
            for username in settings.TESTER_USERNAMES:
                connection.execute(
                    text(
                        "UPDATE users SET role = 'tester' "
                        "WHERE LOWER(username) = LOWER(:username) AND role = 'user'"
                    ),
                    {"username": username},
                )

        if "plan" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN plan VARCHAR(20) NOT NULL DEFAULT 'FREE'"))

        connection.execute(
            text("UPDATE users SET role = 'admin' WHERE LOWER(username) = LOWER(:username)"),
            {"username": settings.SUPER_ADMIN_USERNAME},
        )
        # Retire legacy access labels. VIP previously implied tester access;
        # the one-off personal Xyphoe role returns to the standard user role.
        connection.execute(text("UPDATE users SET role = 'tester' WHERE role = 'vip'"))
        connection.execute(text("UPDATE users SET role = 'user' WHERE role = 'xyphoe'"))

        if "last_seen_at" not in user_columns:
            connection.execute(text(f"ALTER TABLE users ADD COLUMN last_seen_at {timestamp_type}"))

        if "avatar_id" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN avatar_id VARCHAR(32) NOT NULL DEFAULT 'arcade-green'"))

        if "retroachievements_username" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN retroachievements_username VARCHAR(64)"))
        if "retroachievements_token" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN retroachievements_token TEXT"))
        if "retroachievements_ulid" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN retroachievements_ulid VARCHAR(26)"))

        if "system" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN system VARCHAR(32) NOT NULL DEFAULT 'cpc'"))

        if "hosting_mode" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN hosting_mode VARCHAR(16) NOT NULL DEFAULT 'multiplayer'"))
        if "hosting_started_at" not in room_columns:
            connection.execute(text(f"ALTER TABLE rooms ADD COLUMN hosting_started_at {timestamp_type}"))
            # Existing rooms predate the solo/hosted distinction. Keep them joinable,
            # but do not charge unknown historical launches to the new daily allowance.

        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_rooms_owner_mode_created "
            "ON rooms (owner_user_id, hosting_mode, created_at)"
        ))

        if "party_max_players" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN party_max_players INTEGER NOT NULL DEFAULT 2"))

        if "arcade_multiplayer" not in room_columns:
            connection.execute(text(
                f"ALTER TABLE rooms ADD COLUMN arcade_multiplayer BOOLEAN NOT NULL DEFAULT {false_default}"
            ))

        if "current_game" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN current_game VARCHAR(512)"))

        if "shared_link_game_id" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN shared_link_game_id VARCHAR(32)"))

        if "link_games" in table_names:
            link_game_columns = {column["name"] for column in inspector.get_columns("link_games")}
            if "platform" not in link_game_columns:
                connection.execute(text("ALTER TABLE link_games ADD COLUMN platform VARCHAR(16) NOT NULL DEFAULT 'amiga'"))

        if "is_private" not in room_columns:
            connection.execute(text(f"ALTER TABLE rooms ADD COLUMN is_private BOOLEAN NOT NULL DEFAULT {false_default}"))
        if "password_hash" not in room_columns:
            connection.execute(text("ALTER TABLE rooms ADD COLUMN password_hash VARCHAR(255)"))

        if "feedback_items" in table_names:
            connection.execute(text("UPDATE feedback_items SET status = 'unstarted' WHERE status = 'open'"))
            connection.execute(text("UPDATE feedback_items SET status = 'in_review' WHERE status = 'reviewing'"))
            connection.execute(text("UPDATE feedback_items SET status = 'resolved' WHERE status = 'done'"))

        bool_type = "BOOLEAN" if dialect == "postgresql" else "BOOLEAN"
        if "tournaments" in table_names:
            tournament_columns = {column["name"] for column in inspector.get_columns("tournaments")}
            if "is_public" not in tournament_columns:
                connection.execute(text(
                    f"ALTER TABLE tournaments ADD COLUMN is_public {bool_type} NOT NULL DEFAULT {true_default}"
                ))
            if "rom_file_name" not in tournament_columns:
                connection.execute(text("ALTER TABLE tournaments ADD COLUMN rom_file_name VARCHAR(255)"))
            if "system" not in tournament_columns:
                connection.execute(text("ALTER TABLE tournaments ADD COLUMN system VARCHAR(32)"))
            if "definition_id" not in tournament_columns:
                connection.execute(text("ALTER TABLE tournaments ADD COLUMN definition_id VARCHAR(96)"))
            if "rom_hashes" not in tournament_columns:
                connection.execute(text("ALTER TABLE tournaments ADD COLUMN rom_hashes VARCHAR(400)"))

        if "mame_leaderboard_games" not in table_names:
            id_column = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if dialect == "postgresql" else "id INTEGER PRIMARY KEY"
            connection.execute(text(
                "CREATE TABLE mame_leaderboard_games ("
                f"{id_column}, "
                "rom_name VARCHAR(64) NOT NULL UNIQUE, "
                "display_name VARCHAR(255) NOT NULL, "
                f"leaderboard_supported {bool_type} NOT NULL DEFAULT {false_default}, "
                "score_source VARCHAR(16) NOT NULL DEFAULT 'unsupported', "
                "parser VARCHAR(32) NOT NULL DEFAULT 'unsupported', "
                f"enabled {bool_type} NOT NULL DEFAULT {false_default}, "
                f"created_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL"
                ")"
            ))
            connection.execute(text("CREATE INDEX ix_mame_leaderboard_games_rom_name ON mame_leaderboard_games (rom_name)"))
        else:
            mame_game_columns = {column["name"] for column in inspector.get_columns("mame_leaderboard_games")}
            if "display_name" not in mame_game_columns:
                connection.execute(text("ALTER TABLE mame_leaderboard_games ADD COLUMN display_name VARCHAR(255) NOT NULL DEFAULT ''"))
            if "leaderboard_supported" not in mame_game_columns:
                connection.execute(text(
                    f"ALTER TABLE mame_leaderboard_games ADD COLUMN leaderboard_supported {bool_type} NOT NULL DEFAULT {false_default}"
                ))
            if "score_source" not in mame_game_columns:
                connection.execute(text("ALTER TABLE mame_leaderboard_games ADD COLUMN score_source VARCHAR(16) NOT NULL DEFAULT 'unsupported'"))
            if "parser" not in mame_game_columns:
                connection.execute(text("ALTER TABLE mame_leaderboard_games ADD COLUMN parser VARCHAR(32) NOT NULL DEFAULT 'unsupported'"))
            if "enabled" not in mame_game_columns:
                connection.execute(text(
                    f"ALTER TABLE mame_leaderboard_games ADD COLUMN enabled {bool_type} NOT NULL DEFAULT {false_default}"
                ))
            if "created_at" not in mame_game_columns:
                connection.execute(text(
                    f"ALTER TABLE mame_leaderboard_games ADD COLUMN created_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL"
                ))

        if "mame_high_scores" not in table_names:
            id_column = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if dialect == "postgresql" else "id INTEGER PRIMARY KEY"
            connection.execute(text(
                "CREATE TABLE mame_high_scores ("
                f"{id_column}, "
                "user_id INTEGER NOT NULL, "
                "rom_name VARCHAR(64) NOT NULL, "
                "score INTEGER NOT NULL, "
                "initials VARCHAR(16), "
                "rank_in_game INTEGER, "
                "session_id VARCHAR(128) NOT NULL, "
                "source_path VARCHAR(512), "
                "parser VARCHAR(32) NOT NULL, "
                f"created_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL, "
                "FOREIGN KEY(user_id) REFERENCES users (id), "
                "CONSTRAINT uq_mame_high_score_user_rom UNIQUE "
                "(user_id, rom_name)"
                ")"
            ))
            connection.execute(text("CREATE INDEX ix_mame_high_scores_user_id ON mame_high_scores (user_id)"))
            connection.execute(text("CREATE INDEX ix_mame_high_scores_rom_name ON mame_high_scores (rom_name)"))
            connection.execute(text("CREATE INDEX ix_mame_high_scores_score ON mame_high_scores (score)"))
            connection.execute(text("CREATE INDEX ix_mame_high_scores_session_id ON mame_high_scores (session_id)"))
            connection.execute(text("CREATE INDEX ix_mame_high_scores_created_at ON mame_high_scores (created_at)"))
        else:
            mame_score_columns = {column["name"] for column in inspector.get_columns("mame_high_scores")}
            if "user_id" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN user_id INTEGER"))
            if "rom_name" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN rom_name VARCHAR(64) NOT NULL DEFAULT ''"))
            if "score" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN score INTEGER NOT NULL DEFAULT 0"))
            if "initials" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN initials VARCHAR(16)"))
            if "rank_in_game" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN rank_in_game INTEGER"))
            if "session_id" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN session_id VARCHAR(128) NOT NULL DEFAULT ''"))
            if "source_path" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN source_path VARCHAR(512)"))
            if "parser" not in mame_score_columns:
                connection.execute(text("ALTER TABLE mame_high_scores ADD COLUMN parser VARCHAR(32) NOT NULL DEFAULT 'unsupported'"))
            if "created_at" not in mame_score_columns:
                connection.execute(text(
                    f"ALTER TABLE mame_high_scores ADD COLUMN created_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL"
                ))

        if "amiga_high_scores" not in table_names:
            id_column = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if dialect == "postgresql" else "id INTEGER PRIMARY KEY"
            connection.execute(text(
                "CREATE TABLE amiga_high_scores ("
                f"{id_column}, "
                "user_id INTEGER NOT NULL, "
                "game_key VARCHAR(64) NOT NULL, "
                "score INTEGER NOT NULL, "
                "initials VARCHAR(16), "
                "session_id VARCHAR(128) NOT NULL, "
                "source_path VARCHAR(512), "
                "parser VARCHAR(64) NOT NULL, "
                f"created_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL, "
                "FOREIGN KEY(user_id) REFERENCES users (id), "
                "CONSTRAINT uq_amiga_high_score_user_game UNIQUE (user_id, game_key)"
                ")"
            ))
            connection.execute(text("CREATE INDEX ix_amiga_high_scores_user_id ON amiga_high_scores (user_id)"))
            connection.execute(text("CREATE INDEX ix_amiga_high_scores_game_key ON amiga_high_scores (game_key)"))
            connection.execute(text("CREATE INDEX ix_amiga_high_scores_score ON amiga_high_scores (score)"))
            connection.execute(text("CREATE INDEX ix_amiga_high_scores_session_id ON amiga_high_scores (session_id)"))
            connection.execute(text("CREATE INDEX ix_amiga_high_scores_created_at ON amiga_high_scores (created_at)"))

        # Remove a development-only Donkey Kong score without affecting any
        # legitimate score the same user may achieve after this cleanup.
        connection.execute(
            text(
                "DELETE FROM mame_high_scores "
                "WHERE rom_name = 'dkong' "
                "AND score = 765000 "
                "AND created_at < :cutoff "
                "AND user_id IN ("
                "SELECT id FROM users WHERE LOWER(username) = LOWER(:username)"
                ")"
            ),
            {
                "cutoff": "2026-07-30 00:00:00+00:00",
                "username": "OldStyleGaming",
            },
        )

        # The former Donkey Kong parser scanned every three-byte window in the
        # .hi file and misread non-score row data as 900,000 for this account.
        # Correct the confirmed personal best while deploying the fixed parser.
        connection.execute(
            text(
                "UPDATE mame_high_scores SET score = 49000 "
                "WHERE rom_name = 'dkong' "
                "AND score = 900000 "
                "AND user_id IN ("
                "SELECT id FROM users WHERE LOWER(username) = LOWER(:username)"
                ")"
            ),
            {"username": "OldStyleGaming"},
        )

        # One-off data fixes run once each, recorded in data_fixes so a restart
        # never applies them twice.
        if "data_fixes" not in table_names:
            connection.execute(text(
                "CREATE TABLE IF NOT EXISTS data_fixes ("
                "name VARCHAR(64) PRIMARY KEY, "
                f"applied_at {timestamp_type} DEFAULT CURRENT_TIMESTAMP NOT NULL"
                ")"
            ))

        def claim_data_fix(name):
            result = connection.execute(
                text("INSERT INTO data_fixes (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                {"name": name},
            )
            return result.rowcount == 1

        # Thunder Force IV keeps score/10 in RAM (the last 0 is drawn, not stored).
        # Scores recorded before the x10 multiplier was added are a tenth too low.
        if claim_data_fix("thunderforce4-score-x10"):
            definition = {"definition_id": "megadrive:ThunderForceIV"}
            if "auto_high_scores" in table_names:
                connection.execute(
                    text("UPDATE auto_high_scores SET score = score * 10 WHERE definition_id = :definition_id"),
                    definition,
                )
            tournament_filter = "tournament_id IN (SELECT id FROM tournaments WHERE definition_id = :definition_id)"
            if "tournament_scores" in table_names and "tournaments" in table_names:
                connection.execute(
                    text(f"UPDATE tournament_scores SET score = score * 10 WHERE {tournament_filter}"),
                    definition,
                )
            if "tournament_notifications" in table_names and "tournaments" in table_names:
                connection.execute(
                    text(f"UPDATE tournament_notifications SET actor_score = actor_score * 10 WHERE {tournament_filter}"),
                    definition,
                )

        if "developer_games" in table_names:
            game_columns = {column["name"] for column in inspector.get_columns("developer_games")}
            if "ai_use" not in game_columns:
                connection.execute(text("ALTER TABLE developer_games ADD COLUMN ai_use VARCHAR(20)"))

        if "developer_sessions" in table_names:
            session_columns = {column["name"] for column in inspector.get_columns("developer_sessions")}
            for column in ("started_at", "expires_at", "ended_at"):
                if column not in session_columns:
                    connection.execute(text(f"ALTER TABLE developer_sessions ADD COLUMN {column} {timestamp_type}"))
            if "fetches" not in session_columns:
                connection.execute(text("ALTER TABLE developer_sessions ADD COLUMN fetches INTEGER NOT NULL DEFAULT 0"))
            if "preview" not in session_columns:
                connection.execute(text(f"ALTER TABLE developer_sessions ADD COLUMN preview BOOLEAN NOT NULL DEFAULT {false_default}"))
