"""One authored, offline quest rehearsal. No ROM/save adapter or model tools.

All input is explicitly synthetic player input. A local checksum detects damage,
not forged play or ownership. Native integration/acceptance remains a separate gate.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

QUEST_ID = "helix-wayward-sign-v1"
MAX_DEFINITION_BYTES = 12288
MAX_PAYLOAD_BYTES = 16384
TEXT_KEYS = frozenset("offer declined accepted clue_scratches clue_guide clue_reference "
    "hypothesis_joint hypothesis_moved nautil_prepare nautil_test ferro_prepare ferro_test "
    "unavailable need_clues cancelled resume choose_solution solution_lock solution_split "
    "result_lock result_split hook_lock hook_split".split())
BASELINE = {
    "acceptance_sha256": "bf09007a880e16a733595fe16f0edca0de40abee4753583ce348b4c101a8acd8",
    "rom_sha256": "43c3c0d093f6dca2bc6d05cea3d4de4b0d74c0ef85086da994c2d471d7521433",
    "elf_sha256": "be39fdfa31c4b6617cca803d4d0146e20a2dcf527eec7d8befdc2d12565803a9",
    "source_identity_sha256": "34c9ed45b44e0a0e2ca99119d152abf13346b6ed2106ccfe313cb1bfc48538b2",
    "region_package_sha256": "719aca9d6d78f3e4bdbdd349759d5215b893518721facd8e582dbcfeffa92c51",
    "individual_package_sha256": "0c6a6c3ab374e1731aab4cf9b0fe87e9e548236ec5798c327a901d168e3b8dc6",
}
FOUNDERS = {
    "NAUTIL": ("dbb3501ac61e851146ea1c7d45c0d395b5d8849727c6e7c9cd87a51dfb8c5815", "ground"),
    "FERRO": ("878a18fd8f5bea9388f710164fe288f72d2a0e18af2c4c9e84c892ed4760221f", "raised"),
}
CLUE_LOCATIONS = {"scratches": "sign", "guide": "guide", "reference": "post"}
Founder = Literal["NAUTIL", "FERRO"]
Location = Literal["guide", "sign", "post"]
Availability = Literal["ready", "boxed", "fainted", "missing", "invalid"]


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read_json(raw: str):
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("invalid bounded JSON") from exc


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always")

    @field_validator("schema_version", "revision", mode="before", check_fields=False)
    @classmethod
    def numeric_versions(cls, value):
        if type(value) is not int:
            raise ValueError("schema and content versions must be integers")
        return value


class TextPair(Strict):
    en: tuple[str, ...] = Field(min_length=1, max_length=3)
    pt: tuple[str, ...] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def bounded(self):
        for line in self.en + self.pt:
            if not re.fullmatch(r"[ -~]{1,32}", line) or any(c in line for c in "{}$\\"):
                raise ValueError("text must be short, literal and free of script controls")
        return self


class QuestDefinition(Strict):
    schema_version: Literal[1]
    quest_id: Literal["helix-wayward-sign-v1"]
    revision: Literal[1]
    status: Literal["host_prototype"]
    text: dict[str, TextPair]

    @model_validator(mode="after")
    def complete(self):
        if set(self.text) != TEXT_KEYS:
            raise ValueError("exact authored text vocabulary required")
        if len(canonical(self.model_dump(mode="json")).encode()) > MAX_DEFINITION_BYTES:
            raise ValueError("quest exceeds definition budget")
        return self


def load_definition(path: str | Path) -> QuestDefinition:
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_DEFINITION_BYTES + 1)
    if len(raw) > MAX_DEFINITION_BYTES:
        raise ValueError("definition file exceeds budget")
    parsed = _read_json(raw.decode("utf-8"))
    return QuestDefinition.model_validate_json(canonical(parsed))


class QuestState(Strict):
    version: int = Field(default=0, ge=0, le=2147483647)
    accepted: bool = False
    clues: tuple[Literal["scratches", "guide", "reference"], ...] = ()
    hypothesis: Literal["none", "joint", "moved"] = "none"
    finding: Literal["none", "loose_collar"] = "none"
    method: Literal["none", "ground", "raised"] = "none"
    resolution: Literal["none", "lock", "split"] = "none"

    @model_validator(mode="after")
    def possible(self):
        if tuple(sorted(set(self.clues))) != self.clues:
            raise ValueError("clues must be unique and canonical")
        if not self.accepted and (self.clues or self.hypothesis != "none"
                or self.finding != "none" or self.method != "none" or self.resolution != "none"
                or self.version):
            raise ValueError("no attributed progress before acceptance")
        if (self.finding == "none") != (self.method == "none"):
            raise ValueError("finding requires a performed test")
        if self.finding != "none" and not {"scratches", "reference"} <= set(self.clues):
            raise ValueError("test requires both physical clues")
        if self.resolution != "none" and self.finding == "none":
            raise ValueError("resolution requires a confirmed mechanism")
        minimum = (int(self.accepted) + len(self.clues) + int(self.hypothesis != "none")
                   + int(self.finding != "none") + int(self.resolution != "none"))
        if self.version < minimum:
            raise ValueError("impossible progress revision")
        return self


class CommandBase(Strict):
    expected_version: int = Field(ge=0, le=2147483647)
    origin: Literal["fixture_player"]


class SimpleCommand(CommandBase):
    action: Literal["accept", "decline", "cancel", "leave", "resume", "review", "prepare_test", "complete_test"]


class InspectCommand(CommandBase):
    action: Literal["inspect"]
    clue: Literal["scratches", "guide", "reference"]


class HypothesisCommand(CommandBase):
    action: Literal["hypothesize"]
    hypothesis: Literal["joint", "moved"]


class ResolveCommand(CommandBase):
    action: Literal["resolve"]
    solution: Literal["lock", "split"]


Command = Annotated[SimpleCommand | InspectCommand | HypothesisCommand | ResolveCommand,
                    Field(discriminator="action")]
COMMAND = TypeAdapter(Command)


class Envelope(Strict):
    schema_version: Literal[1] = 1
    origin: Literal["synthetic_fixture"] = "synthetic_fixture"
    rules_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    baseline: dict[str, str]
    definition: QuestDefinition
    definition_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    founder: Founder
    state: QuestState

    @model_validator(mode="after")
    def pinned(self):
        if self.baseline != BASELINE:
            raise ValueError("baseline is not accepted v13")
        if digest(self.definition.model_dump(mode="json")) != self.definition_sha256:
            raise ValueError("definition pin mismatch")
        if self.state.method not in ("none", FOUNDERS[self.founder][1]):
            raise ValueError("test method does not belong to retained founder")
        return self


def rules_digest():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class QuestSession:
    """A single synthetic history. Each durable input commits atomically offline.

    The small SQLite file is NOT an Emerald save; B/cancel leaves accepted notes.
    Only a future native adapter may connect these rules to ordinary Save/Continue.
    """

    def __init__(self, connection):
        self._db = connection
        self._preview: tuple[int, str] | None = None
        self._envelope = self._load()

    @staticmethod
    def _connect(path):
        db = sqlite3.connect(path, isolation_level=None, timeout=2)
        db.execute("PRAGMA trusted_schema=OFF")
        return db

    @classmethod
    def create(cls, path, definition: QuestDefinition, founder: Founder):
        definition = QuestDefinition.model_validate_json(definition.model_dump_json())
        envelope = Envelope(rules_sha256=rules_digest(), baseline=dict(BASELINE),
            definition=definition, definition_sha256=digest(definition.model_dump(mode="json")),
            founder=founder, state=QuestState())
        # Exclusive creation, including broken symlinks; never reuse an old save/store.
        path = Path(path)
        with path.open("xb"):
            pass
        db = cls._connect(path)
        try:
            db.execute("CREATE TABLE quest (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                       "payload TEXT NOT NULL, checksum TEXT NOT NULL)")
            raw = canonical(envelope.model_dump(mode="json"))
            db.execute("INSERT INTO quest VALUES (1, ?, ?)", (raw, hashlib.sha256(raw.encode()).hexdigest()))
            return cls(db)
        except BaseException:
            db.close()
            raise

    @classmethod
    def open(cls, path):
        path = Path(path)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError("expected an existing bounded fixture store")
        db = cls._connect(path)
        try:
            return cls(db)
        except BaseException:
            db.close()
            raise

    def _load(self):
        try:
            rows = self._db.execute("SELECT singleton, payload, checksum FROM quest LIMIT 2").fetchall()
            if len(rows) != 1 or rows[0][0] != 1:
                raise ValueError("missing single quest history")
            _, raw, checksum = rows[0]
            if not isinstance(raw, str) or len(raw.encode()) > MAX_PAYLOAD_BYTES:
                raise ValueError("oversized quest state")
            if hashlib.sha256(raw.encode()).hexdigest() != checksum:
                raise ValueError("quest state checksum mismatch")
            value = Envelope.model_validate_json(canonical(_read_json(raw)))
            if value.rules_sha256 != rules_digest():
                raise ValueError("retain the pinned quest runtime; migration is not implemented")
            if hasattr(self, "_envelope"):
                before = self._envelope.model_dump(mode="json", exclude={"state"})
                after = value.model_dump(mode="json", exclude={"state"})
                if before != after:
                    raise ValueError("an ongoing quest cannot replace its dependencies or founder")
            return value
        except sqlite3.DatabaseError as exc:
            raise ValueError("invalid quest database; no repair attempted") from exc

    @property
    def state(self):
        return self._load().state

    @property
    def founder(self):
        return self._envelope.founder

    @property
    def definition_sha256(self):
        return self._envelope.definition_sha256

    def text(self, key, language="en"):
        if key not in TEXT_KEYS or language not in ("en", "pt"):
            raise ValueError("unsupported text or language")
        return getattr(self._envelope.definition.text[key], language)

    def knowledge(self):
        state = self.state
        return {
            "clues": list(state.clues),
            "hypothesis": None if state.hypothesis == "none" else state.hypothesis,
            "confirmed_facts": [] if state.finding == "none" else ["loose_collar"],
            "unresolved": ["who_moved_the_sign", "why_the_marks_were_made"],
            "result": None if state.resolution == "none" else state.resolution,
            "origin": "synthetic_fixture",
        }

    def consequence(self):
        resolution = self.state.resolution
        return {
            "orientation": {"none": "unresolved", "lock": "single_fixed_arrow", "split": "fixed_low_marker"}[resolution],
            "wind_sample_available": None if resolution == "none" else resolution == "split",
            "cues_to_read": {"none": 0, "lock": 1, "split": 2}[resolution],
            "next_offer_proposal": {"none": None, "lock": "shelter_sightline", "split": "compare_wind_notes"}[resolution],
            "next_quest_implemented": False,
        }

    def _recap(self, state):
        if state.resolution != "none":
            return ("result_" + state.resolution,)
        if not state.accepted:
            return ("offer",)
        if state.finding != "none":
            return ("choose_solution", "solution_lock", "solution_split")
        if not {"scratches", "reference"} <= set(state.clues):
            return ("need_clues",)
        return ("resume",)

    def act(self, command: dict, *, location: Location, availability: Availability = "ready"):
        try:
            cmd = COMMAND.validate_python(command)
            if location not in ("guide", "sign", "post") or availability not in (
                    "ready", "boxed", "fainted", "missing", "invalid"):
                raise ValueError("unsupported fixture location or companion state")
            self._db.execute("BEGIN IMMEDIATE")
        except (ValueError, sqlite3.DatabaseError):
            self._preview = None
            raise
        try:
            envelope = self._load()
            state = envelope.state
            if cmd.expected_version != state.version:
                self._preview = None
                raise ValueError("stale quest version; review before choosing")
            if location != "sign" or availability != "ready":
                self._preview = None
            updates, text = self._step(state, cmd, location, availability)
            if updates:
                candidate = state.model_dump(mode="json") | updates | {"version": state.version + 1}
                new_state = QuestState.model_validate_json(canonical(candidate))
                payload = envelope.model_dump(mode="json") | {"state": new_state.model_dump(mode="json")}
                # Revalidate at the write boundary, including founder-specific method.
                raw = canonical(Envelope.model_validate_json(canonical(payload)).model_dump(mode="json"))
                if len(raw.encode()) > MAX_PAYLOAD_BYTES:
                    raise ValueError("quest persistence budget exceeded")
                self._db.execute("UPDATE quest SET payload=?, checksum=? WHERE singleton=1",
                    (raw, hashlib.sha256(raw.encode()).hexdigest()))
                self._preview = None
            self._db.execute("COMMIT")
            return text
        except BaseException:
            self._preview = None
            self._db.execute("ROLLBACK")
            raise

    def _step(self, state, cmd, location, availability):
        action = cmd.action
        if action in ("cancel", "leave", "decline"):
            self._preview = None
            if state.resolution != "none":
                return {}, self._recap(state)
            return {}, ("declined" if action == "decline" else "cancelled",)
        if action in ("resume", "review"):
            self._preview = None
            return {}, self._recap(state)
        if action == "inspect":
            self._preview = None
            if CLUE_LOCATIONS[cmd.clue] != location:
                raise ValueError("clue cannot be observed remotely")
            updates = {}
            if state.accepted and state.resolution == "none" and cmd.clue not in state.clues:
                updates["clues"] = sorted((*state.clues, cmd.clue))
            return updates, ("clue_" + cmd.clue,)
        if action == "accept":
            if location != "guide":
                raise ValueError("accept at the guide")
            return ({}, self._recap(state)) if state.accepted else ({"accepted": True}, ("accepted",))
        if not state.accepted:
            raise ValueError("explicit player acceptance required")
        if state.resolution != "none":
            if action == "resolve" and cmd.solution == state.resolution:
                return {}, ("result_" + state.resolution,)
            raise ValueError("result is retained; replay cannot choose again")
        if action == "hypothesize":
            self._preview = None
            if state.finding != "none":
                raise ValueError("a confirmed mechanism is separate from an earlier hypothesis")
            updates = {} if state.hypothesis == cmd.hypothesis else {"hypothesis": cmd.hypothesis}
            return updates, ("hypothesis_" + cmd.hypothesis,)
        if location != "sign":
            raise ValueError("perform the experiment or solution at the sign")
        if availability != "ready":
            self._preview = None
            return {}, ("unavailable",)
        if action in ("prepare_test", "complete_test"):
            if state.finding != "none":
                return {}, self._recap(state)
            if not {"scratches", "reference"} <= set(state.clues):
                return {}, ("need_clues",)
            method = FOUNDERS[self.founder][1]
            if action == "prepare_test":
                self._preview = (state.version, method)
                return {}, (self.founder.lower() + "_prepare",)
            if self._preview != (state.version, method):
                raise ValueError("prepare the physical test again after cancelling or leaving")
            return {"finding": "loose_collar", "method": method}, (
                self.founder.lower() + "_test", "choose_solution", "solution_lock", "solution_split")
        if action == "resolve":
            if state.finding == "none":
                raise ValueError("test the mechanism before selecting a solution")
            return {"resolution": cmd.solution}, ("result_" + cmd.solution,)
        raise ValueError("unsupported action")

    def close(self):
        self._preview = None
        self._db.close()


def command(session, action, **fields):
    """Convenience for fixture drivers, never registered as an agent tool."""
    return {"action": action, "origin": "fixture_player", "expected_version": session.state.version, **fields}


def measure_text(definition: QuestDefinition, game_root: Path):
    """Use the actual font/charmap and native glyph aliases, not a screenshot."""
    fonts = (game_root / "src/fonts.c").read_text()
    match = re.search(r"gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};", fonts, re.S)
    if match is None:
        raise ValueError("native font table unavailable")
    widths = [int(number) for number in re.findall(r"\d+", match[1])]
    # The four composed Portuguese tildes inherit their base letters' advance
    # widths. Their unused PNG slots still have blank-glyph widths; measuring
    # those raw entries would incorrectly admit overflowing authored text.
    constants = {name: int(code, 16) for name, code in re.findall(
        r"^#define\s+(CHAR_\w+)\s+0x([0-9A-Fa-f]+)\b",
        (game_root / "include/constants/characters.h").read_text(), re.M)}
    helper = (game_root / "src/helix_font.c").read_text().split("const u16 *HelixLatinGlyph", 1)[0]
    aliases = {constants[name]: constants[base] for name, base in re.findall(
        r"case\s+(CHAR_\w+):\s*return\s+(CHAR_\w+);", helper)}
    charmap = {}
    for line in (game_root / "charmap.txt").read_text().splitlines():
        match = re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b", line)
        if match:
            charmap[match[1].replace(r"\'", "'")] = int(match[2], 16)
    lengths = []
    text_bytes = 0
    for pair in definition.text.values():
        for lines in (pair.en, pair.pt):
            text_bytes += sum(len(line) for line in lines) + len(lines)
            for line in lines:
                if set(line) - charmap.keys():
                    raise ValueError("text contains unsupported native glyph")
                width = sum(widths[aliases.get(charmap[char], charmap[char])] for char in line)
                if width > 208:
                    raise ValueError("quest text exceeds native dialogue width")
                lengths.append(width)
    return {"packets": len(definition.text) * 2, "lines": len(lengths),
            "max_line_pixels": max(lengths), "native_text_bytes_estimate": text_bytes,
            "definition_bytes": len(canonical(definition.model_dump(mode="json")).encode())}
