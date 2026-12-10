"""SQLite lưu dự án, tài khoản, hàng đợi video, lịch sử đăng, video trên kênh & YouTube."""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import config

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v", ".mkv", ".avi"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    name TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    TEXT UNIQUE NOT NULL,
    profile_name  TEXT,
    username      TEXT DEFAULT '',
    proxy         TEXT DEFAULT '',
    project       TEXT DEFAULT 'Dự án mặc định',
    upload_dir    TEXT DEFAULT '',
    caption       TEXT DEFAULT '',
    hashtags      TEXT DEFAULT '',
    logged        TEXT DEFAULT 'No',
    status        TEXT DEFAULT 'Sẵn sàng',
    uploaded      INTEGER DEFAULT 0,
    last_upload   TEXT DEFAULT '',
    note          TEXT DEFAULT '',
    enabled       INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS yt_channels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel     TEXT NOT NULL,
    account_id  INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    folder      TEXT DEFAULT '',
    title_tpl   TEXT DEFAULT '',
    status      TEXT DEFAULT 'Sẵn sàng'
);
CREATE TABLE IF NOT EXISTS channel_videos (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    url TEXT, title TEXT, duration TEXT, privacy TEXT, posted TEXT, stage TEXT,
    views INTEGER DEFAULT 0, likes INTEGER DEFAULT 0, comments INTEGER DEFAULT 0,
    updated TEXT,
    PRIMARY KEY(account_id, video_id)
);
CREATE TABLE IF NOT EXISTS video_trash (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    title      TEXT DEFAULT '',
    deleted_at TEXT DEFAULT '',
    days_left  TEXT DEFAULT '',
    PRIMARY KEY(account_id, video_id)
);
CREATE TABLE IF NOT EXISTS yt_seen (
    channel_id INTEGER NOT NULL,
    video_id   TEXT NOT NULL,
    PRIMARY KEY(channel_id, video_id)
);
CREATE TABLE IF NOT EXISTS videos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id    INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    path          TEXT NOT NULL,
    caption       TEXT DEFAULT '',
    hashtags      TEXT DEFAULT '',
    schedule_at   TEXT DEFAULT '',
    status        TEXT DEFAULT 'pending',
    error         TEXT DEFAULT '',
    updated_at    TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS proxy_store (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    proxy       TEXT UNIQUE NOT NULL,
    ptype       TEXT DEFAULT 'http',
    status      TEXT DEFAULT 'Chưa check',
    latency_ms  INTEGER DEFAULT 0,
    exit_ip     TEXT DEFAULT '',
    country     TEXT DEFAULT '',
    timezone    TEXT DEFAULT '',
    checked_at  TEXT DEFAULT '',
    note        TEXT DEFAULT ''
);
"""

ACCOUNT_EXTRA_COLS = (
    ("followers", "INTEGER DEFAULT 0"),
    ("likes", "INTEGER DEFAULT 0"),
    ("posts", "INTEGER DEFAULT 0"),
    ("stats_at", "TEXT DEFAULT ''"),
    ("cookie", "TEXT DEFAULT ''"),
    ("ptype", "TEXT DEFAULT 'http'"),
    ("email", "TEXT DEFAULT ''"),
    ("deleted", "INTEGER DEFAULT 0"),
    ("views_total", "INTEGER DEFAULT 0"),
    ("views_30d", "INTEGER DEFAULT 0"),
    ("country", "TEXT DEFAULT ''"),
    ("shadow", "TEXT DEFAULT ''"),
    ("vvp", "INTEGER DEFAULT 0"),
    ("videos_at", "TEXT DEFAULT ''"),
    # K2D TOOL v2.0 fields
    ("password", "TEXT DEFAULT ''"),
    ("totp_secret", "TEXT DEFAULT ''"),
    ("passmail", "TEXT DEFAULT ''"),
    ("mail_kp", "TEXT DEFAULT ''"),
    ("passmail_kp", "TEXT DEFAULT ''"),
    ("refresh_token", "TEXT DEFAULT ''"),
    ("client_id", "TEXT DEFAULT ''"),
    ("earned", "REAL DEFAULT 0.0"),
    ("balance", "REAL DEFAULT 0.0"),
    ("cs", "TEXT DEFAULT 'No'"),
    ("rpm", "TEXT DEFAULT '—'"),
    ("kyc", "TEXT DEFAULT 'No'"),
    ("reapply", "TEXT DEFAULT 'No'"),
    ("privacy", "TEXT DEFAULT 'PUBLIC'"),
    ("vat", "TEXT DEFAULT 'No'"),
    ("paypal", "TEXT DEFAULT 'No'"),
    ("browser_type", "TEXT DEFAULT 'gpm'"),
    ("color_row", "TEXT DEFAULT ''"),
    ("music_query", "TEXT DEFAULT ''"),
    ("avt_path", "TEXT DEFAULT ''"),
)

CHANNEL_VIDEO_EXTRA_COLS = (
    ("shares", "INTEGER DEFAULT 0"),
    ("violation_detail", "TEXT DEFAULT ''"),
    ("penalty_code", "TEXT DEFAULT ''"),
    ("appealed", "INTEGER DEFAULT 0"),
)

VIDEO_EXTRA_COLS = (
    ("privacy", "TEXT DEFAULT 'public'"),
    ("cover", "TEXT DEFAULT ''"),
    ("source", "TEXT DEFAULT 'Máy tính'"),
    ("uid", "TEXT DEFAULT ''"),
    ("queued", "INTEGER DEFAULT 0"),
    ("original_link", "TEXT DEFAULT ''"),
)


class DB:
    def __init__(self, path: Path | None = None):
        db_path = path if path is not None else config.DB_FILE
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.execute("PRAGMA temp_store = MEMORY")
        self.conn.execute("PRAGMA cache_size = -16000")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()
        self._migrate()

    def _migrate(self) -> None:
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(accounts)")}
        for col, ddl in ACCOUNT_EXTRA_COLS:
            if col not in have:
                self.conn.execute(f"ALTER TABLE accounts ADD COLUMN {col} {ddl}")

        have_cv = {r[1] for r in self.conn.execute("PRAGMA table_info(channel_videos)")}
        for col, ddl in CHANNEL_VIDEO_EXTRA_COLS:
            if col not in have_cv:
                self.conn.execute(f"ALTER TABLE channel_videos ADD COLUMN {col} {ddl}")

        # Ensure videos table allows nullable account_id & non-unique path (for "Tất cả" distribution)
        vinfo = list(self.conn.execute("PRAGMA table_info(videos)"))
        have_v = {r[1] for r in vinfo}
        acc_notnull = next((r[3] for r in vinfo if r[1] == "account_id"), 0)
        if acc_notnull:
            self._rebuild_videos_table(have_v)
            have_v = {r[1] for r in self.conn.execute("PRAGMA table_info(videos)")}
        for col, ddl in VIDEO_EXTRA_COLS:
            if col not in have_v:
                self.conn.execute(f"ALTER TABLE videos ADD COLUMN {col} {ddl}")

        # Populate uid for existing videos
        for r in self.conn.execute("SELECT id FROM videos WHERE uid='' OR uid IS NULL").fetchall():
            self.conn.execute("UPDATE videos SET uid=? WHERE id=?", (str(uuid.uuid4()), r[0]))

        # Seed default project & existing projects
        self.conn.execute("INSERT OR IGNORE INTO projects(name) VALUES('Dự án mặc định')")
        for r in self.conn.execute("SELECT DISTINCT project FROM accounts WHERE project IS NOT NULL AND project != ''"):
            self.conn.execute("INSERT OR IGNORE INTO projects(name) VALUES(?)", (r[0],))
        # Chỉ mục tăng tốc truy vấn bảng tài khoản, hàng chờ video & video trên kênh
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_acc_st ON videos(account_id, status)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_accounts_del_proj ON accounts(deleted, project)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_cv_acc ON channel_videos(account_id)")
        self.conn.commit()
        self._acct_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(accounts)")} - {"id"}
        self._vid_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(videos)")} - {"id"}
        self._px_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(proxy_store)")} - {"id"}

    @staticmethod
    def _validate_cols(fields: dict, allowed: set[str], table: str) -> dict:
        bad = [k for k in fields if k not in allowed]
        if bad:
            raise ValueError(f"Tên cột không hợp lệ cho bảng {table}: {bad}")
        return fields

    def _rebuild_videos_table(self, old_cols: set[str]) -> None:
        self.conn.execute("PRAGMA foreign_keys = OFF")
        self.conn.execute("""
            CREATE TABLE videos_new (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id    INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
                path          TEXT NOT NULL,
                caption       TEXT DEFAULT '',
                hashtags      TEXT DEFAULT '',
                schedule_at   TEXT DEFAULT '',
                status        TEXT DEFAULT 'pending',
                error         TEXT DEFAULT '',
                updated_at    TEXT DEFAULT '',
                privacy       TEXT DEFAULT 'public',
                cover         TEXT DEFAULT '',
                source        TEXT DEFAULT 'Máy tính',
                uid           TEXT DEFAULT '',
                queued        INTEGER DEFAULT 0
            )
        """)
        common = [c for c in ("id", "account_id", "path", "caption", "hashtags", "schedule_at",
                              "status", "error", "updated_at", "privacy", "cover", "source") if c in old_cols]
        cols_csv = ", ".join(common)
        self.conn.execute(f"INSERT INTO videos_new({cols_csv}) SELECT {cols_csv} FROM videos")
        self.conn.execute("DROP TABLE videos")
        self.conn.execute("ALTER TABLE videos_new RENAME TO videos")
        self.conn.execute("PRAGMA foreign_keys = ON")

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def x(self, sql: str, args: tuple = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    # ------------------------------------------------------------ projects
    def projects(self) -> list[str]:
        rows = self.q("""SELECT name FROM projects
                         UNION SELECT DISTINCT project FROM accounts WHERE deleted=0 AND project != ''
                         ORDER BY 1""")
        names = [r[0] for r in rows if r[0]]
        if "Dự án mặc định" in names:
            names.remove("Dự án mặc định")
            names.insert(0, "Dự án mặc định")
        return names

    def create_project(self, name: str) -> None:
        if name.strip():
            self.x("INSERT OR IGNORE INTO projects(name) VALUES(?)", (name.strip(),))

    def remove_project(self, name: str) -> None:
        self.x("DELETE FROM projects WHERE name=?", (name,))

    # ------------------------------------------------------------ accounts
    def upsert_profile(self, profile_id: str, name: str, proxy: str, browser_type: str = "gpm") -> None:
        self.x("""INSERT INTO accounts(profile_id, profile_name, proxy, browser_type) VALUES(?,?,?,?)
                  ON CONFLICT(profile_id) DO UPDATE SET profile_name=excluded.profile_name,
                  proxy=CASE WHEN excluded.proxy != '' THEN excluded.proxy ELSE accounts.proxy END""",
               (profile_id, name, proxy, browser_type))

    def accounts(self, project: str | None = None) -> list[sqlite3.Row]:
        sql = """SELECT a.*, (SELECT COUNT(*) FROM videos v WHERE v.account_id=a.id AND v.status='pending') AS pending
                 FROM accounts a"""
        if project and project != "Tất cả":
            return self.q(sql + " WHERE a.deleted=0 AND a.project=? ORDER BY a.id", (project,))
        return self.q(sql + " WHERE a.deleted=0 ORDER BY a.id")

    def trash(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM accounts WHERE deleted=1 ORDER BY id")

    def add_account(self, profile_id: str, name: str, **fields) -> int:
        self.x("INSERT OR IGNORE INTO accounts(profile_id, profile_name) VALUES(?,?)", (profile_id, name))
        acc = self.q("SELECT id FROM accounts WHERE profile_id=?", (profile_id,))[0]["id"]
        if "project" in fields and fields["project"]:
            self.create_project(fields["project"])
        if fields:
            self.update_account(acc, deleted=0, **fields)
        return acc

    def account(self, acc_id: int) -> sqlite3.Row | None:
        rows = self.q("SELECT * FROM accounts WHERE id=?", (acc_id,))
        return rows[0] if rows else None

    def update_account(self, acc_id: int, **fields) -> None:
        if not fields:
            return
        self._validate_cols(fields, self._acct_cols, "accounts")
        if "project" in fields and fields["project"]:
            self.create_project(fields["project"])
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE accounts SET {cols} WHERE id=?", (*fields.values(), acc_id))

    def delete_account(self, acc_id: int) -> None:
        self.x("DELETE FROM accounts WHERE id=?", (acc_id,))

    # --------------------------------------------------- video trên kênh
    def save_channel_videos(self, acc_id: int, items: list[dict]) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.lock:
            self.conn.execute("DELETE FROM channel_videos WHERE account_id=?", (acc_id,))
            self.conn.executemany(
                """INSERT OR REPLACE INTO channel_videos(
                       account_id, video_id, url, title, duration, privacy, posted,
                       stage, views, likes, comments, shares, violation_detail, penalty_code, appealed, updated
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(acc_id, v["video_id"], v.get("url", ""), v.get("title", ""), v.get("duration", ""),
                  v.get("privacy", ""), v.get("posted", ""), v.get("stage", ""),
                  int(v.get("views", 0)), int(v.get("likes", 0)), int(v.get("comments", 0)),
                  int(v.get("shares", 0)), v.get("violation_detail", ""), v.get("penalty_code", ""),
                  int(v.get("appealed", 0)), now) for v in items])
            self.conn.commit()

    def channel_videos(self, acc_id: int) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM channel_videos WHERE account_id=? ORDER BY rowid", (acc_id,))

    def remove_channel_video(self, acc_id: int, video_id: str) -> None:
        self.x("DELETE FROM channel_videos WHERE account_id=? AND video_id=?", (acc_id, video_id))

    def mark_channel_video_appealed(self, acc_id: int, video_id: str) -> None:
        self.x("UPDATE channel_videos SET appealed=1 WHERE account_id=? AND video_id=?", (acc_id, video_id))

    # --------------------------------------------------- video trash (30d)
    def save_video_trash(self, acc_id: int, items: list[dict]) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM video_trash WHERE account_id=?", (acc_id,))
            self.conn.executemany(
                "INSERT OR REPLACE INTO video_trash(account_id, video_id, title, deleted_at, days_left) VALUES(?,?,?,?,?)",
                [(acc_id, v["video_id"], v.get("title", ""), v.get("deleted_at", ""), v.get("days_left", ""))
                 for v in items])
            self.conn.commit()

    def video_trash(self, acc_id: int) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM video_trash WHERE account_id=? ORDER BY rowid", (acc_id,))

    def remove_video_trash(self, acc_id: int, video_id: str) -> None:
        self.x("DELETE FROM video_trash WHERE account_id=? AND video_id=?", (acc_id, video_id))

    # ---------------------------------------------------------- youtube
    def yt_channels(self) -> list[sqlite3.Row]:
        return self.q("""SELECT c.*, a.profile_name, a.username FROM yt_channels c
                         LEFT JOIN accounts a ON a.id=c.account_id ORDER BY c.id""")

    def yt_seen(self, channel_id: int) -> set[str]:
        return {r[0] for r in self.q("SELECT video_id FROM yt_seen WHERE channel_id=?", (channel_id,))}

    def yt_mark(self, channel_id: int, video_id: str) -> None:
        self.x("INSERT OR IGNORE INTO yt_seen VALUES(?,?)", (channel_id, video_id))

    # -------------------------------------------------------------- videos
    def add_video(self, path: str, account_id: int | None = None, caption: str = "",
                  source: str = "Máy tính", privacy: str = "public", cover: str = "",
                  schedule_at: str = "", queued: int = 0, original_link: str = "") -> int:
        uid = str(uuid.uuid4())
        cap = caption or Path(path).stem
        return self.x(
            """INSERT INTO videos(account_id, path, caption, source, privacy, cover, schedule_at, uid, queued, original_link)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (account_id, str(path), cap, source, privacy, cover, schedule_at, uid, queued, original_link))

    def load_folder(self, acc_id: int | None, folder: str, source: str = "Folder") -> int:
        """Thêm các video trong thư mục vào bảng video trong 1 transaction duy nhất (siêu nhanh)."""
        p_dir = Path(folder or "")
        if not p_dir.is_dir():
            return 0
        existing = {
            r[0] for r in (
                self.q("SELECT path FROM videos WHERE account_id=?", (acc_id,))
                if acc_id is not None else self.q("SELECT path FROM videos WHERE account_id IS NULL")
            )
        }
        batch = []
        for f in sorted(p_dir.iterdir()):
            if f.suffix.lower() in VIDEO_EXTS and f.is_file() and str(f) not in existing:
                batch.append((acc_id, str(f), f.stem, source, "public", "", "", str(uuid.uuid4()), 0, ""))
        if not batch:
            return 0
        with self.lock:
            self.conn.executemany(
                """INSERT INTO videos(account_id, path, caption, source, privacy, cover, schedule_at, uid, queued, original_link)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                batch,
            )
            self.conn.commit()
        return len(batch)

    def load_files(self, acc_id: int | None, files: list[str], source: str = "Folder") -> int:
        batch = []
        for fp in files:
            p = Path(fp)
            if p.is_file():
                batch.append((acc_id, str(p), p.stem, source, "public", "", "", str(uuid.uuid4()), 0, ""))
        if not batch:
            return 0
        with self.lock:
            self.conn.executemany(
                """INSERT INTO videos(account_id, path, caption, source, privacy, cover, schedule_at, uid, queued, original_link)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                batch,
            )
            self.conn.commit()
        return len(batch)

    def videos(self, acc_id: int | None = None, include_unassigned: bool = True) -> list[sqlite3.Row]:
        sql = """SELECT v.*, COALESCE(a.profile_name, '') AS profile_name, COALESCE(a.username, '') AS username
                 FROM videos v LEFT JOIN accounts a ON a.id=v.account_id"""
        if acc_id is not None:
            return self.q(sql + " WHERE v.account_id=? ORDER BY v.id", (acc_id,))
        if not include_unassigned:
            return self.q(sql + " WHERE v.account_id IS NOT NULL ORDER BY v.id")
        return self.q(sql + " ORDER BY v.id")

    def queued_videos(self, acc_id: int | None = None) -> list[sqlite3.Row]:
        sql = """SELECT v.*, COALESCE(a.profile_name, '') AS profile_name, COALESCE(a.username, '') AS username
                 FROM videos v JOIN accounts a ON a.id=v.account_id
                 WHERE v.account_id IS NOT NULL AND (v.queued=1 OR v.status IN ('pending','running'))"""
        if acc_id is not None:
            return self.q(sql + " AND v.account_id=? ORDER BY v.id", (acc_id,))
        return self.q(sql + " ORDER BY v.account_id, v.id")

    def next_videos(self, acc_id: int, limit: int) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM videos WHERE account_id=? AND status='pending' ORDER BY id LIMIT ?",
                      (acc_id, limit))

    def set_video(self, vid: int, status: str, error: str = "") -> None:
        self.x("UPDATE videos SET status=?, error=?, updated_at=? WHERE id=?",
               (status, error[:500], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), vid))

    def update_video(self, vid: int, **fields) -> None:
        if not fields:
            return
        self._validate_cols(fields, self._vid_cols, "videos")
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE videos SET {cols} WHERE id=?", (*fields.values(), vid))

    def reset_videos(self, ids: list[int]) -> None:
        if not ids:
            return
        with self.lock:
            self.conn.executemany("UPDATE videos SET status='pending', error='' WHERE id=?", [(vid,) for vid in ids])
            self.conn.commit()

    def delete_videos(self, ids: list[int]) -> None:
        if not ids:
            return
        with self.lock:
            self.conn.executemany("DELETE FROM videos WHERE id=?", [(vid,) for vid in ids])
            self.conn.commit()

    def mark_uploaded(self, acc_id: int) -> None:
        self.x("UPDATE accounts SET uploaded=uploaded+1, last_upload=? WHERE id=?",
               (datetime.now().strftime("%Y-%m-%d %H:%M"), acc_id))

    # --------------------------------------------------------- proxy store
    def proxies(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM proxy_store ORDER BY id DESC")

    def add_proxies(self, lines: list[str], ptype: str = "http", note: str = "") -> int:
        added = 0
        with self.lock:
            for raw in lines:
                s = raw.strip()
                if not s:
                    continue
                pt = ptype
                for prefix in ("http://", "https://", "socks5://", "socks4://"):
                    if s.lower().startswith(prefix):
                        pt = prefix.split("://")[0].replace("https", "http")
                        s = s[len(prefix):]
                        break
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO proxy_store(proxy, ptype, note) VALUES(?,?,?)",
                    (s, pt, note),
                )
                if cur.rowcount:
                    added += 1
            self.conn.commit()
        return added

    def update_proxy(self, pid: int, **fields) -> None:
        if not fields:
            return
        self._validate_cols(fields, self._px_cols, "proxy_store")
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE proxy_store SET {cols} WHERE id=?", (*fields.values(), pid))

    def delete_proxies(self, ids: list[int]) -> None:
        for pid in ids:
            self.x("DELETE FROM proxy_store WHERE id=?", (pid,))

    def clear_dead_proxies(self) -> int:
        with self.lock:
            cur = self.conn.execute("DELETE FROM proxy_store WHERE status LIKE 'Die%' OR status LIKE 'Lỗi%'")
            self.conn.commit()
            return cur.rowcount
