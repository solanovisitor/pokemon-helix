"""Explicit host preferences, separate from NPC suggestions and native facts.

Corrections append immutable provenance and patch only named fields. Reset is a
new preference revision; it never clears dialogue, jobs, budgets or game history.
"""
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from game_agents.public_lore import validate_public_text
from game_agents.quest_program import canonical, digest, require

STYLES = ("exploration", "combat", "care", "research", "novelty", "challenge")


def preference_command(utterance):
    require(type(utterance) is str and len(utterance) <= 400, "project_player_utterance_bounds")
    validate_public_text(utterance)
    text = "".join(c for c in unicodedata.normalize("NFKD", utterance.lower()) if not unicodedata.combining(c))
    phrases = [p.strip(" .!?") for p in re.split(r"[;\n]", text) if p.strip(" .!?")]
    inspect = {"inspect preferences", "show preferences", "ver preferencias", "mostrar preferencias"}
    focus_queries = {"show sample limit": "sample_limit", "ver limite de amostras": "sample_limit",
                     "show method preference": "method", "ver preferencia de metodo": "method",
                     "show combat permission": "avoid_combat", "ver permissao de combate": "avoid_combat"}
    for key, portuguese in (("exploration", "exploracao"), ("combat", "combate"), ("care", "cuidado"),
                            ("research", "pesquisa"), ("novelty", "novidade"), ("challenge", "desafio")):
        focus_queries["show " + key + " preference"] = "style." + key
        focus_queries["ver preferencia de " + portuguese] = "style." + key
    focus = focus_queries.get(phrases[0]) if len(phrases) == 1 else None
    reset = {"reset preferences", "redefinir preferencias"}
    patch = {}
    def put(key, value):
        require(key not in patch or patch[key] == value, "project_conflicting_player_constraints")
        patch[key] = value
    for phrase in phrases:
        if phrase in {"less combat", "no combat", "menos combate", "sem combate"}:
            put("avoid_combat", True); put("style.combat", -2)
        elif phrase in {"allow combat", "permitir combate"}:
            put("avoid_combat", False); put("style.combat", 0)
        elif phrase in {"keep the sample", "preserve the sample", "preservar a amostra", "guardar a amostra", "sem gastar amostra"}:
            put("sample_limit", 0)
        elif phrase in {"no sample limit", "sem limite de amostras"}:
            put("sample_limit", None)
        else:
            limit = re.fullmatch(r"(?:use up to|usar ate) ([0-9]{1,3}) (?:samples?|amostras?)", phrase)
            if limit:
                put("sample_limit", int(limit[1])); continue
            for style, portuguese in (("exploration", "exploracao"), ("combat", "combate"),
                    ("care", "cuidado"), ("research", "pesquisa"), ("novelty", "novidade"), ("challenge", "desafio")):
                if phrase in {"more " + style, "mais " + portuguese}:
                    put("style." + style, 2)
                    if style == "combat": put("avoid_combat", False)
                if phrase in {"less " + style, "menos " + portuguese} and style != "combat":
                    put("style." + style, -2)
    resetting = bool(set(phrases) & reset)
    require(not resetting or not patch and len(phrases) == 1, "project_conflicting_player_constraints")
    return {"kind": "correct" if patch or resetting else "inspect" if focus or len(phrases) == 1 and phrases[0] in inspect else None,
            "patch": patch, "reset": resetting, "focus": focus}


def _defaults():
    return {"style_weights": dict.fromkeys(STYLES, 0), "avoid_combat": False, "sample_limit": None, "method": 0}


def _validate_patch(patch):
    require(type(patch) is dict and set(patch) <= {"avoid_combat", "sample_limit", "method", *("style." + s for s in STYLES)},
            "project_preference_patch")
    for key, value in patch.items():
        require((type(value) is bool if key == "avoid_combat" else
                 value is None or type(value) is int and 0 <= value <= 999 if key == "sample_limit" else
                 type(value) is int and 0 <= value <= 3 if key == "method" else
                 type(value) is int and -2 <= value <= 2), "project_preference_value")


class PreferenceJournal:
    def __init__(self, path, *, build_sha256):
        require(type(build_sha256) is str and re.fullmatch(r"[a-f0-9]{64}", build_sha256), "preference_build")
        self.path, self.build = Path(path), build_sha256
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS project_preference_config(build TEXT PRIMARY KEY);
              CREATE TABLE IF NOT EXISTS project_preference_heads(scope TEXT PRIMARY KEY,body TEXT NOT NULL,sha TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS project_preference_events(id TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL,result TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS project_preference_legacy(scope TEXT NOT NULL,source TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(scope,source));
            """)
            old = db.execute("SELECT build FROM project_preference_config").fetchone()
            require(old is None or old[0] == self.build, "preference_build_changed")
            db.execute("INSERT OR IGNORE INTO project_preference_config VALUES(?)", (self.build,))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        self.path.chmod(0o600)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            with db: yield db
        finally:
            db.close()

    def scope(self, context):
        require(context.provenance.build_sha256 == self.build, "preference_context_build")
        return digest([self.build, context.provenance.history_scope])

    def _read(self, db, scope):
        row = db.execute("SELECT body,sha FROM project_preference_heads WHERE scope=?", (scope,)).fetchone()
        if row is None: return {"revision": 0, "explicit": _defaults(), "provenance": {}}
        body = json.loads(row[0])
        require(digest(body) == row[1], "project_preferences_corrupt")
        return body

    @staticmethod
    def _patch(state, patch, provenance):
        _validate_patch(patch)
        for key, value in patch.items():
            if key.startswith("style."): state["explicit"]["style_weights"][key[6:]] = value
            else: state["explicit"][key] = value
            state["provenance"][key] = provenance

    @staticmethod
    def _write(db, scope, state):
        db.execute("INSERT OR REPLACE INTO project_preference_heads VALUES(?,?,?)", (scope, canonical(state), digest(state)))

    def snapshot(self, context, *, db=None):
        with self.connect() if db is None else nullcontext(db) as conn:
            return self._read(conn, self.scope(context))

    def has_event(self, context, event_id, *, db):
        return db.execute("SELECT 1 FROM project_preference_events WHERE id=?",
                          (digest([self.scope(context), event_id]),)).fetchone() is not None

    def seed_legacy(self, context, *, source, patch, event_id, db=None):
        """Import each old store once; late imports never override corrections."""
        require(source in {"broker", "method"}, "preference_legacy_source")
        _validate_patch(patch)
        scope = self.scope(context)
        with self.connect() if db is None else nullcontext(db) as conn:
            if db is None: conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM project_preference_legacy WHERE scope=? AND source=?", (scope, source)).fetchone(): return
            state = self._read(conn, scope)
            applicable = {k: v for k, v in patch.items() if k not in state["provenance"]}
            self._patch(state, applicable, {"source": "legacy_explicit", "event_id": event_id})
            self._write(conn, scope, state)
            conn.execute("INSERT INTO project_preference_legacy VALUES(?,?,?)", (scope, source, canonical(patch)))

    def apply(self, context, *, event_id, source, patch, reset=False, utterance="", npc_id=None, db=None):
        require(source in {"explicit_player_text", "native_hns_control"} and type(reset) is bool
                and type(event_id) is str and re.fullmatch(r"[a-f0-9]{64}", event_id), "project_preference_source")
        _validate_patch(patch)
        require(not reset or not patch, "project_conflicting_player_constraints")
        scope = self.scope(context)
        body = {"patch": patch, "reset": reset, "source": source, "utterance": utterance,
                "npc_id": npc_id, "language": context.language}
        identifier = digest([scope, event_id])
        with self.connect() if db is None else nullcontext(db) as conn:
            if db is None: conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT body,sha,result FROM project_preference_events WHERE id=?", (identifier,)).fetchone()
            if old:
                require(old[:2] == (canonical(body), digest(body)), "project_preference_rebinding")
                return self._read(conn, scope)
            state = self._read(conn, scope)
            if reset:
                defaults = _defaults()
                patch = {**{k: v for k, v in defaults.items() if k != "style_weights"},
                         **{"style." + k: v for k, v in defaults["style_weights"].items()}}
            self._patch(state, patch, {"source": source, "event_id": event_id})
            state["revision"] += 1
            self._write(conn, scope, state)
            conn.execute("INSERT INTO project_preference_events VALUES(?,?,?,?,?)", (identifier, scope, canonical(body), digest(body), digest(state)))
            return state
