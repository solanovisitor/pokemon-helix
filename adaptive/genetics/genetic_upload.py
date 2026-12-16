"""Explicit private genetic-file intake; no networking, inference or native writes.

Personal derivatives deliberately do not implement the public/synthetic genesis
contract. Receipts and tags are sensitive local data, not anonymous identifiers.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import zlib

from genetics.primers import LOCI, VirtualGenome, canonical, hash_id

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIRECTORY = ROOT / ".local/helix-private-genetics"
TRANSFORMATION = "helix-private-personal-contribution-v1"
CONSENT = "local-validation-fictional-genetics-no-export-v1"
SCHEMA = "genera-csv-rsid-chromosome-position-result-v1"
FAILURES = ("columns", "marker", "chromosome", "position", "result")
CHROMOSOMES = frozenset(str(v) for v in range(1, 27)) | {"X", "Y", "MT", "M"}


class GeneticImportError(ValueError):
    """Fixed diagnostics only. Never reflect rows, paths, IDs or parser errors."""


@dataclass(frozen=True)
class Limits:
    compressed_bytes: int = 64 * 1024 * 1024
    expanded_bytes: int = 128 * 1024 * 1024
    line_bytes: int = 4096
    rows: int = 2_000_000
    minimum_called_rows: int = 16


@dataclass(repr=False, frozen=True)
class ParsedFile:
    # Tags must not accidentally appear in repr/logs. Only counts() is shareable.
    content_tag: str = field(repr=False)
    statistics: dict

    def counts(self):
        return json.loads(json.dumps(self.statistics))


def private_path(value: str | Path) -> Path:
    """Reject tracked/artifact paths and symlink destinations before any write."""
    path = Path(value).absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise GeneticImportError("Private storage must not use symlinks.")
    path = path.resolve(strict=False)
    if path == ROOT or (ROOT in path.parents and ROOT / ".local" not in path.parents):
        raise GeneticImportError("Personal genetic storage inside this repository must stay under .local.")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise GeneticImportError("Private storage requires a regular unlinked file.")
    return path


def _parents(path):
    missing = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for parent in reversed(missing):
        parent.mkdir(mode=0o700)


def write_private_report(path: str | Path, value: dict):
    path = private_path(path)
    _parents(path)
    # Reports are immutable, and must never overwrite a trainer database/source.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _checksum(stream, maximum):
    digest, total = hashlib.sha256(), 0
    while chunk := stream.read(65536):
        total += len(chunk)
        if total > maximum:
            raise GeneticImportError("Compressed input exceeds the supported size.")
        digest.update(chunk)
    return digest.digest()


def parse_genera(path: str | Path, *, local_key: bytes, consent: str, limits: Limits = Limits()) -> ParsedFile:
    """Stream validated rows into a keyed local tag; retain no raw variant table.

    The commutative keyed accumulator identifies equivalent row order/CSV quoting
    and gzip metadata. Marker IDs are opaque and may identify multiple exported
    records; no conflicting call is selected or corrected. It is a local duplicate
    check, not proof of donor identity, laboratory authenticity or human uniqueness.
    """
    if consent != CONSENT:
        raise GeneticImportError("Explicit consent to private local genetic processing is required.")
    if not isinstance(local_key, bytes) or len(local_key) != 32:
        raise GeneticImportError("A private local transformation key is required.")
    if not isinstance(limits, Limits) or any(type(v) is not int or v < 1 for v in vars(limits).values()):
        raise GeneticImportError("Positive bounded parser limits are required.")
    counts = {"schema": SCHEMA, "compression": "gzip", "delimiter": "comma", "columns": 4,
              "rows": 0, "unique_rows": 0, "unique_called_rows": 0, "called_rows": 0, "no_call_rows": 0, "blank_rows": 0,
              "comment_rows": 0, "compressed_bytes": 0, "expanded_bytes": 0,
              "failure_counts": dict.fromkeys(FAILURES, 0), "source_unchanged": False,
              "structural_notes": {"repeated_marker_rows": 0, "exact_duplicate_rows": 0,
                                   "rows_differing_from_first_call_at_record_key": 0}}
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > limits.compressed_bytes:
                raise GeneticImportError("Input must be a bounded regular gzip file.")
            counts["compressed_bytes"] = before.st_size
            original = _checksum(source, limits.compressed_bytes)
            source.seek(0)
            seen_markers, seen_rows, first_calls, accumulator, header = set(), set(), {}, 0, False
            with gzip.GzipFile(fileobj=source, mode="rb") as expanded:
                while line := expanded.readline(limits.line_bytes + 1):
                    counts["expanded_bytes"] += len(line)
                    if len(line) > limits.line_bytes or counts["expanded_bytes"] > limits.expanded_bytes:
                        raise GeneticImportError("Expanded input or line exceeds the supported size.")
                    text = line.decode("utf-8-sig" if not header else "utf-8").strip()
                    if not text:
                        counts["blank_rows"] += 1
                        continue
                    if text.startswith("#"):
                        counts["comment_rows"] += 1
                        continue
                    row = next(csv.reader([text], strict=True))
                    if not header:
                        if [v.strip().lower() for v in row] != ["rsid", "chromosome", "position", "result"]:
                            raise GeneticImportError("Unsupported genetic CSV header; no fields were imported.")
                        header = True
                        continue
                    counts["rows"] += 1
                    if counts["rows"] > limits.rows:
                        raise GeneticImportError("Genetic input exceeds the supported row count.")
                    if len(row) != 4:
                        counts["failure_counts"]["columns"] += 1
                        continue
                    marker, chromosome, position, result = (v.strip() for v in row)
                    chromosome, result = chromosome.upper(), result.upper()
                    invalid = []
                    if not 1 <= len(marker) <= 128 or any(not 33 <= ord(c) <= 126 for c in marker):
                        invalid.append("marker")
                    if chromosome not in CHROMOSOMES:
                        invalid.append("chromosome")
                    if not re.fullmatch(r"[1-9][0-9]{0,9}", position) or int(position) > 2_147_483_647:
                        invalid.append("position")
                    missing = result in {"--", "00", "NN", "N", "0", "NA", "N/A"}
                    if not missing and not re.fullmatch(r"[ACGTID]{1,2}", result):
                        invalid.append("result")
                    if invalid:
                        for reason in invalid:
                            counts["failure_counts"][reason] += 1
                        continue
                    counts["no_call_rows" if missing else "called_rows"] += 1
                    marker_tag = hmac.digest(local_key, b"marker\0" + marker.encode(), "sha256")[:16]
                    if marker_tag in seen_markers:
                        counts["structural_notes"]["repeated_marker_rows"] += 1
                    seen_markers.add(marker_tag)
                    row_tag = hmac.digest(local_key, b"row\0" + canonical([marker, chromosome, int(position), result]), "sha256")
                    if row_tag in seen_rows:
                        counts["structural_notes"]["exact_duplicate_rows"] += 1
                        continue
                    seen_rows.add(row_tag)
                    record_key = hmac.digest(local_key, b"record-key\0" + canonical([marker, chromosome, int(position)]), "sha256")[:16]
                    call_tag = hmac.digest(local_key, b"call\0" + result.encode(), "sha256")[:16]
                    if record_key in first_calls and first_calls[record_key] != call_tag:
                        counts["structural_notes"]["rows_differing_from_first_call_at_record_key"] += 1
                    first_calls.setdefault(record_key, call_tag)
                    counts["unique_rows"] += 1
                    if not missing:
                        counts["unique_called_rows"] += 1
                    accumulator = (accumulator + int.from_bytes(row_tag, "big")) % (1 << 256)
            source.seek(0)
            unchanged = original == _checksum(source, limits.compressed_bytes)
            after, located = os.fstat(source.fileno()), os.stat(path, follow_symlinks=False)
            fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns")
            counts["source_unchanged"] = unchanged and all(getattr(before, v) == getattr(after, v) == getattr(located, v) for v in fields)
            if not counts["source_unchanged"]:
                raise GeneticImportError("Source changed during validation; no import was accepted.")
            if not header or counts["unique_called_rows"] < limits.minimum_called_rows:
                raise GeneticImportError("Insufficient validated genotype rows for a local contribution.")
            tag = hmac.digest(local_key, b"dataset-v1\0" + canonical([SCHEMA, counts["unique_rows"], accumulator]), "sha256").hex()
            return ParsedFile(tag, counts)
    except GeneticImportError:
        raise
    except (OSError, EOFError, UnicodeError, csv.Error, ValueError, OverflowError, zlib.error):
        raise GeneticImportError("Genetic file could not be safely parsed; no import was accepted.") from None


class GeneticImportStore:
    """Sensitive local records only; no raw file copies, public mint or export."""
    def __init__(self, path: str | Path = DEFAULT_DIRECTORY / "imports.sqlite3"):
        self.path = private_path(path)
        _parents(self.path)
        descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        os.close(descriptor)
        self.path.chmod(0o600)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS metadata(version INTEGER PRIMARY KEY, local_key BLOB NOT NULL);
          CREATE TABLE IF NOT EXISTS owners(trainer_id TEXT PRIMARY KEY, revision INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY, content_tag TEXT UNIQUE NOT NULL,
            trainer_id TEXT NOT NULL, profile_revision INTEGER NOT NULL, revision INTEGER NOT NULL,
            status TEXT NOT NULL, statistics TEXT NOT NULL, derivative TEXT, consent TEXT NOT NULL,
            created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS eligibility(import_id TEXT PRIMARY KEY, receipt_id TEXT UNIQUE NOT NULL,
            policy_status TEXT NOT NULL, issuance_status TEXT NOT NULL);
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES(1,?)", (secrets.token_bytes(32),))
        row = self.db.execute("SELECT version,local_key FROM metadata").fetchall()
        if len(row) != 1 or row[0]["version"] != 1 or len(row[0]["local_key"]) != 32:
            self.close()
            raise GeneticImportError("Unsupported private import store.")
        self._key = bytes(row[0]["local_key"])

    def close(self):
        self.db.close()

    def revision(self, trainer_id: str) -> int:
        hash_id(trainer_id)
        row = self.db.execute("SELECT revision FROM owners WHERE trainer_id=?", (trainer_id,)).fetchone()
        return row[0] if row else 0

    def receipt(self, import_id: str, *, trainer_id: str) -> dict:
        row = self.db.execute("SELECT * FROM imports WHERE id=? AND trainer_id=?", (import_id, trainer_id)).fetchone()
        if row is None:
            raise GeneticImportError("Private contribution was not found for this trainer.")
        reward = self.db.execute("SELECT * FROM eligibility WHERE import_id=?", (import_id,)).fetchone()
        return {"schema_version": 1, "import_id": row["id"], "trainer_id": row["trainer_id"],
                "profile_revision": row["profile_revision"], "revision": row["revision"], "status": row["status"],
                "statistics": json.loads(row["statistics"]), "consent": row["consent"], "created_at": row["created_at"],
                "retention": {"raw_copy": False, "derivative": "local_private_only" if row["derivative"] else "removed",
                              "external_export": False},
                "game_integration": "private_virtual_contribution_only_native_admission_blocked",
                "eligibility": {"receipt_id": reward["receipt_id"], "policy_status": reward["policy_status"],
                                "issuance_status": reward["issuance_status"], "token_issued": False,
                                "quantity": None, "currency": None, "chain": None}}

    def import_file(self, path: str | Path, *, trainers, trainer_id: str, profile_revision: int,
                    expected_revision: int, consent: str) -> dict:
        if consent != CONSENT:
            raise GeneticImportError("Explicit consent to private local genetic processing is required.")
        if type(expected_revision) is not int or expected_revision < 0 or type(profile_revision) is not int:
            raise GeneticImportError("Explicit current local revisions are required.")
        try:
            if trainers.profile(trainer_id)["revision"] != profile_revision:
                raise GeneticImportError("Trainer profile changed; select its current revision.")
        except (KeyError, ValueError):
            raise GeneticImportError("Select a valid current local trainer profile.") from None
        parsed = parse_genera(path, local_key=self._key, consent=consent)
        if any(parsed.statistics["failure_counts"].values()):
            # Invalid rows never silently disappear into a successful import.
            return {"accepted": False, "statistics": parsed.counts(), "reason": "invalid_rows", "token_issued": False}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if trainers.profile(trainer_id)["revision"] != profile_revision:
                raise GeneticImportError("Trainer profile changed during validation.")
            old = self.db.execute("SELECT id,trainer_id,status FROM imports WHERE content_tag=?", (parsed.content_tag,)).fetchone()
            if old:
                if old["trainer_id"] != trainer_id or old["status"] != "active":
                    raise GeneticImportError("This local contribution is already bound or revoked; no new eligibility was created.")
                import_id, duplicate = old["id"], True
            else:
                revision = self.revision(trainer_id)
                if revision != expected_revision:
                    raise GeneticImportError("Private imports changed; reread the current revision.")
                import_id, duplicate = secrets.token_hex(16), False
                material = hmac.digest(self._key, canonical([TRANSFORMATION, trainer_id, parsed.content_tag]), "sha256")
                derivative = {"schema_version": 1, "mode": "personal_local_only", "transformation": TRANSFORMATION,
                              "export_allowed": False, "virtual_alleles": [b & 15 for b in hashlib.shake_256(material).digest(LOCI)]}
                self.db.execute("INSERT INTO imports VALUES(?,?,?,?,?,'active',?,?,?,?)",
                    (import_id, parsed.content_tag, trainer_id, profile_revision, revision + 1,
                     canonical(parsed.statistics).decode(), canonical(derivative).decode(), consent,
                     datetime.now(timezone.utc).isoformat()))
                self.db.execute("INSERT INTO owners VALUES(?,?) ON CONFLICT(trainer_id) DO UPDATE SET revision=excluded.revision",
                                (trainer_id, revision + 1))
                self.db.execute("INSERT INTO eligibility VALUES(?,?,'pending_policy','issuance_pending')",
                                (import_id, secrets.token_hex(16)))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return {"accepted": True, "duplicate": duplicate, "receipt": self.receipt(import_id, trainer_id=trainer_id)}

    def private_contribution(self, import_id: str, *, trainer_id: str) -> dict:
        row = self.db.execute("SELECT derivative FROM imports WHERE id=? AND trainer_id=? AND status='active'",
                              (import_id, trainer_id)).fetchone()
        if row is None or not row["derivative"]:
            raise GeneticImportError("No active private virtual contribution is available.")
        return json.loads(row["derivative"])

    def preview_virtual_genome(self, import_id: str, *, trainer_id: str, baseline: VirtualGenome) -> dict:
        """Explicit local-only preview using the game's 96-locus virtual type.

        No individual, art request, ancestry claim or admission is created. The
        baseline object is immutable; accepted game contents are not rewritten.
        """
        if not isinstance(baseline, VirtualGenome):
            raise GeneticImportError("An explicitly selected virtual baseline is required.")
        contribution = self.private_contribution(import_id, trainer_id=trainer_id)
        changed = [list(haplotype) for haplotype in baseline.haplotypes]
        for locus in range(0, LOCI, 8):
            changed[0][locus] = (changed[0][locus] + 1 + contribution["virtual_alleles"][locus] % 15) % 16
        return {"schema_version": 1, "mode": "personal_local_only", "export_allowed": False,
                "purpose": "fictional_genome_preview_no_admission",
                "transformation": TRANSFORMATION, "changed_virtual_loci": 12,
                "genotype": VirtualGenome(tuple(tuple(h) for h in changed)).to_dict()}

    def revoke(self, import_id: str, *, trainer_id: str, expected_revision: int) -> dict:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            receipt = self.receipt(import_id, trainer_id=trainer_id)
            if receipt["status"] != "revoked":
                if type(expected_revision) is not int or self.revision(trainer_id) != expected_revision:
                    raise GeneticImportError("Private imports changed; reread the current revision.")
                self.db.execute("UPDATE imports SET status='revoked',derivative=NULL,revision=? WHERE id=?", (expected_revision + 1, import_id))
                self.db.execute("UPDATE owners SET revision=? WHERE trainer_id=?", (expected_revision + 1, trainer_id))
                self.db.execute("UPDATE eligibility SET policy_status='withdrawn',issuance_status='not_issued' WHERE import_id=?", (import_id,))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return self.receipt(import_id, trainer_id=trainer_id)
