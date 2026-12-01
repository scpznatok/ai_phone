from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    statements = (
        """CREATE TABLE users (
            id TEXT PRIMARY KEY, telegram_id TEXT UNIQUE, nickname TEXT NOT NULL,
            avatar INTEGER NOT NULL DEFAULT 0, role TEXT NOT NULL DEFAULT 'player',
            status TEXT NOT NULL DEFAULT 'pending')""",
        """CREATE TABLE sessions (
            hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL)""",
        "CREATE INDEX sessions_user ON sessions(user_id)",
        """CREATE TABLE login_flows (
            state TEXT PRIMARY KEY, browser TEXT NOT NULL, nonce TEXT NOT NULL, verifier TEXT NOT NULL,
            invite TEXT, expires INTEGER NOT NULL)""",
        """CREATE TABLE invites (
            hash TEXT PRIMARY KEY, expires INTEGER NOT NULL, consumed INTEGER,
            creator TEXT NOT NULL REFERENCES users(id))""",
        """CREATE TABLE rooms (
            code TEXT PRIMARY KEY, phase TEXT NOT NULL, deadline REAL, updated REAL NOT NULL,
            state TEXT NOT NULL)""",
        "CREATE INDEX rooms_due ON rooms(phase, deadline)",
        """CREATE TABLE games (
            id TEXT PRIMARY KEY, room TEXT NOT NULL, mode TEXT NOT NULL, finished REAL NOT NULL,
            state TEXT NOT NULL)""",
        """CREATE TABLE participants (
            game TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id), PRIMARY KEY (game,user_id))""",
        "CREATE INDEX participant_games ON participants(user_id,game)",
        """CREATE TABLE jobs (
            id TEXT PRIMARY KEY, room TEXT NOT NULL, game TEXT NOT NULL, stage INTEGER NOT NULL,
            user_id TEXT NOT NULL REFERENCES users(id), provider TEXT NOT NULL, model TEXT NOT NULL,
            created REAL NOT NULL, state TEXT NOT NULL, latency REAL, error TEXT,
            estimate INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX jobs_usage ON jobs(created)",
        """CREATE UNIQUE INDEX jobs_active_user ON jobs(user_id)
           WHERE state IN ('queued','running')""",
        "CREATE INDEX jobs_turn ON jobs(room, game, stage, user_id)",
        """CREATE TABLE favorites (
            user_id TEXT NOT NULL REFERENCES users(id), job TEXT NOT NULL REFERENCES jobs(id),
            PRIMARY KEY (user_id,job))""",
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE audit (
            id INTEGER PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
            action TEXT NOT NULL, target TEXT NOT NULL, previous TEXT, current TEXT, at REAL NOT NULL)""",
    )
    for sql in statements:
        op.execute(sql)


def downgrade():
    for table in (
        "audit",
        "settings",
        "favorites",
        "jobs",
        "participants",
        "games",
        "rooms",
        "invites",
        "login_flows",
        "sessions",
        "users",
    ):
        op.execute(f"DROP TABLE {table}")
