"""Small SQLite store. Queries are tiny, so synchronous sqlite3 is fine at this scale."""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS embeds(
    name TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sent(
    message_id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tags(
    name TEXT PRIMARY KEY, content TEXT NOT NULL, embed TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS warnings(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
    mod_id INTEGER NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL);
"""


class Database:
    def __init__(self, path: str):
        self.con = sqlite3.connect(path)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)

    def _run(self, sql, args=()):
        with self.con:
            return self.con.execute(sql, args)

    # embeds
    def embeds(self) -> dict:
        return {r["name"]: json.loads(r["data"])
                for r in self._run("SELECT name, data FROM embeds ORDER BY name")}

    def get_embed(self, name):
        row = self._run("SELECT data FROM embeds WHERE name=?", (name,)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_embed(self, name, data):
        self._run("INSERT OR REPLACE INTO embeds VALUES(?,?,?)",
                  (name, json.dumps(data), time.time()))

    def delete_embed(self, name):
        self._run("DELETE FROM embeds WHERE name=?", (name,))
        self._run("DELETE FROM sent WHERE name=?", (name,))

    def add_sent(self, message_id, channel_id, name):
        self._run("INSERT OR REPLACE INTO sent VALUES(?,?,?)", (message_id, channel_id, name))

    def sent_messages(self, name):
        return self._run("SELECT message_id, channel_id FROM sent WHERE name=?", (name,)).fetchall()

    def forget_sent(self, message_id):
        self._run("DELETE FROM sent WHERE message_id=?", (message_id,))

    # tags (custom commands)
    def tags(self) -> dict:
        return {r["name"]: {"content": r["content"], "embed": r["embed"]}
                for r in self._run("SELECT * FROM tags ORDER BY name")}

    def save_tag(self, name, content, embed):
        self._run("INSERT OR REPLACE INTO tags VALUES(?,?,?)", (name, content, embed))

    def delete_tag(self, name):
        self._run("DELETE FROM tags WHERE name=?", (name,))

    # settings
    def settings(self) -> dict:
        return {r["key"]: r["value"] for r in self._run("SELECT * FROM settings")}

    def get_setting(self, key):
        return self.settings().get(key, "")

    def set_setting(self, key, value):
        self._run("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))

    # warnings
    def add_warning(self, user_id, mod_id, reason):
        self._run("INSERT INTO warnings(user_id, mod_id, reason, created) VALUES(?,?,?,?)",
                  (user_id, mod_id, reason, time.time()))

    def warnings(self, user_id):
        return self._run("SELECT * FROM warnings WHERE user_id=? ORDER BY id", (user_id,)).fetchall()

    def clear_warnings(self, user_id) -> int:
        return self._run("DELETE FROM warnings WHERE user_id=?", (user_id,)).rowcount
