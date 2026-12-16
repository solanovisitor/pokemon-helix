"""Deterministic, conservative COI teaching catalogue from CanadianInvertebrates-ML.

This is a small retrieval benchmark, not a species identifier or a calibrated
probability model. Source labels are used for evaluation, never retrieval.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

REVISION = "0d2b6c33f0c9d6f4ab6217bebfc378362e5c0046"
SOURCE_SHA256 = "257dbf4a7c90367d54db263cb3fda810dbe6886ce7652913772d5d7b051f037b"
SOURCE_URL = f"https://huggingface.co/datasets/bioscan-ml/CanadianInvertebrates-ML/resolve/{REVISION}/CanInv_metadata.csv"
STUDY_ID = "caninv-coi-v1"
SEED = "helix-caninv-v1:"
ROLES = ("reference", "calibration", "validation", "test", "test_unseen")
BLAST_FIELDS = "qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qlen slen qseq sseq nident gaps"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stable_rank(value: str) -> str:
    return hashlib.sha256((SEED + value).encode()).hexdigest()


def reverse_complement(sequence: str) -> str:
    if not sequence or set(sequence) - set("ACGTN"):
        raise ValueError("Expected nonempty uppercase ACGTN DNA")
    return sequence.translate(str.maketrans("ACGTN", "TGCAN"))[::-1]


def canonical(sequence: str) -> str:
    return min(sequence, reverse_complement(sequence))


@dataclass(frozen=True)
class Specimen:
    processid: str
    genus: str
    species: str
    sequence: str
    source_split: str
    role: str
    dna_bin: str = ""

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.processid):
            raise ValueError("Unsafe specimen identifier")
        if self.role not in ROLES or self.source_split not in {"train", "val", "test", "test_unseen"}:
            raise ValueError("Unknown partition")
        if self.role in {"reference", "calibration"} and self.source_split != "train":
            raise ValueError("Only original train records can be references or calibration")
        if not self.genus or not self.species.startswith(self.genus + " "):
            raise ValueError("Taxonomic label lacks genus prefix")
        if len(self.sequence) > 2000:
            raise ValueError("Barcode exceeds bounded input")
        reverse_complement(self.sequence)


def select_subset(source: Path) -> tuple[list[Specimen], dict]:
    """Choose taxa from split metadata, not from alignment success.

    Ten SHA-ranked genera, two SHA-ranked seen species plus one unseen each.
    Source sequences/labels are retained exactly; train gets a hash-ranked 1/5
    calibration holdout. Caps give a hard maximum of 1,000 records.
    """
    if sha256_file(source) != SOURCE_SHA256:
        raise ValueError("Source SHA-256 does not match pinned dataset")
    groups: dict[tuple[str, str], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    source_counts: Counter = Counter()
    with source.open(newline="") as handle:
        for row in csv.DictReader(handle):
            source_counts[row["split"]] += 1
            genus, species = row["genus"], row["species"]
            # Canonical binomial-shaped labels only. This is not taxonomic curation.
            if row["split"] != "pretrain" and re.fullmatch(r"[A-Z][a-z]+ [a-z]+", species) and species.startswith(genus + " "):
                groups[genus, species][row["split"]].append(row)
    known: dict[str, list[str]] = defaultdict(list)
    unseen: dict[str, list[str]] = defaultdict(list)
    for (genus, species), parts in groups.items():
        if len(parts["train"]) >= 10:
            known[genus].append(species)
        if parts["test_unseen"] and not parts["train"]:
            unseen[genus].append(species)
    genera = sorted((g for g in known if len(known[g]) >= 2 and unseen[g]), key=stable_rank)[:10]
    if len(genera) != 10:
        raise ValueError("Insufficient eligible genera")
    selected: list[Specimen] = []
    selection: dict[str, list[str]] = {}
    caps = {"train": 30, "val": 5, "test": 10, "test_unseen": 10}
    for genus in genera:
        species_list = sorted(known[genus], key=stable_rank)[:2] + sorted(unseen[genus], key=stable_rank)[:1]
        selection[genus] = species_list
        for species in species_list:
            for split in caps:
                rows = sorted(groups[genus, species][split], key=lambda r: stable_rank(r["processid"]))[:caps[split]]
                for i, row in enumerate(rows):
                    role = ("calibration" if i % 5 == 0 else "reference") if split == "train" else {"val": "validation"}.get(split, split)
                    selected.append(Specimen(row["processid"], genus, species, row["dna_barcode"], split, role, row["dna_bin"]))
    if len(selected) > 1000 or len({s.processid for s in selected}) != len(selected):
        raise ValueError("Subset budget or unique-ID constraint failed")
    clean, audit = audit_duplicates(selected)
    return sorted(clean, key=lambda s: s.processid), {"source_split_counts": dict(sorted(source_counts.items())), "selected_taxa": selection, "selection_before_audit": len(selected), "duplicate_audit": audit}


def audit_duplicates(specimens: Iterable[Specimen]) -> tuple[list[Specimen], dict]:
    """Quarantine whole exact/RC groups across roles, never move test into train."""
    groups: dict[str, list[Specimen]] = defaultdict(list)
    for s in specimens:
        groups[canonical(s.sequence)].append(s)
    clean: list[Specimen] = []
    events = []
    for sequence, members in sorted(groups.items()):
        members.sort(key=lambda s: s.processid)
        if len(members) == 1:
            clean.extend(members)
            continue
        cross_role = len({m.role for m in members}) > 1
        conflict = len({m.species for m in members}) > 1
        events.append({"canonical_sha256": hashlib.sha256(sequence.encode()).hexdigest(), "ids": [m.processid for m in members], "roles": sorted({m.role for m in members}), "contains_reverse_complement": len({m.sequence for m in members}) > 1, "label_conflict": conflict, "action": "quarantine_all" if cross_role or conflict else "retain_lowest_id"})
        if not cross_role and not conflict:
            clean.append(members[0])
    return clean, {"groups": events, "removed": sum(len(v) for v in groups.values()) - len(clean), "canonical_sequences_after": len(clean), "cross_role_after": 0}


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


def write_subset(path: Path, specimens: list[Specimen]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(asdict(s), sort_keys=True) + "\n" for s in specimens))


def read_subset(path: Path) -> list[Specimen]:
    return [Specimen(**json.loads(line)) for line in path.read_text().splitlines()]


def write_fasta(path: Path, specimens: Iterable[Specimen]) -> None:
    path.write_text("".join(f">{s.processid}\n{s.sequence}\n" for s in specimens))


@dataclass(frozen=True)
class Hit:
    query_id: str
    reference_id: str
    identity_bp: int
    coverage_bp: int
    bitscore: float
    alignment_length: int
    identical: int
    gaps: int
    qstart: int
    qend: int
    sstart: int
    send: int
    query_alignment: str
    reference_alignment: str


def read_blast(path: Path, specimens: list[Specimen]) -> dict[str, list[Hit]]:
    by_id = {s.processid: s for s in specimens}
    hits: dict[str, list[Hit]] = defaultdict(list)
    for line in path.read_text().splitlines():
        r = dict(zip(BLAST_FIELDS.split(), line.split("\t"), strict=True))
        q, ref = by_id[r["qseqid"]], by_id[r["sseqid"]]
        if q.processid == ref.processid or q.role == "reference" or ref.role != "reference":
            raise ValueError("Self-match or invalid partition in BLAST output")
        qlen, alen, nident = int(r["qlen"]), int(r["length"]), int(r["nident"])
        if qlen != len(q.sequence) or len(ref.sequence) != int(r["slen"]):
            raise ValueError("BLAST sequence lengths disagree")
        hit = Hit(q.processid, ref.processid, round(10000 * nident / alen), round(10000 * (abs(int(r["qend"]) - int(r["qstart"])) + 1) / qlen), float(r["bitscore"]), alen, nident, int(r["gaps"]), int(r["qstart"]), int(r["qend"]), int(r["sstart"]), int(r["send"]), r["qseq"], r["sseq"])
        validate_alignment(hit, q.sequence, ref.sequence)
        hits[q.processid].append(hit)
    for values in hits.values():
        values.sort(key=lambda h: (-h.bitscore, -h.identity_bp, -h.coverage_bp, h.reference_id))
    return dict(hits)


def validate_alignment(hit: Hit, query: str, reference: str) -> None:
    def interval(sequence: str, start: int, end: int) -> str:
        if not 1 <= min(start, end) <= max(start, end) <= len(sequence):
            raise ValueError("Alignment coordinates outside sequence")
        selected = sequence[min(start, end) - 1:max(start, end)]
        return selected if start <= end else reverse_complement(selected)
    qa, sa = hit.query_alignment, hit.reference_alignment
    if qa.replace("-", "") != interval(query, hit.qstart, hit.qend) or sa.replace("-", "") != interval(reference, hit.sstart, hit.send):
        raise ValueError("Alignment does not reproduce source DNA")
    if len(qa) != len(sa) or len(qa) != hit.alignment_length:
        raise ValueError("Alignment length disagreement")
    # BLAST nident includes aligned N/N columns. Preserve that tool metric;
    # N-free query AND reference are required for the reviewed native case.
    if sum(a == b and a != "-" for a, b in zip(qa, sa)) != hit.identical:
        raise ValueError("Aligned identity disagreement")
    if qa.count("-") + sa.count("-") != hit.gaps:
        raise ValueError("Alignment gap disagreement")
    if type(hit.identity_bp) is not int or hit.identity_bp != round(10000 * hit.identical / hit.alignment_length):
        raise ValueError("Alignment identity percentage disagreement")
    if type(hit.coverage_bp) is not int or hit.coverage_bp != round(10000 * (abs(hit.qend - hit.qstart) + 1) / len(query)):
        raise ValueError("Alignment coverage percentage disagreement")


def conclude(query: Specimen, hits: list[Hit], refs: dict[str, Specimen], rule: dict) -> dict:
    """Label-independent genus compatibility; species calling is disabled."""
    usable = [h for h in hits if h.coverage_bp >= rule["min_coverage_bp"]]
    result = {"level": "insufficient", "genus": None, "reason": "no_adequate_alignment", "top_reference_ids": []}
    if len(query.sequence) < rule["min_length"] or query.sequence.count("N") / len(query.sequence) > rule["max_n_fraction"]:
        return {**result, "reason": "insufficient_sequence"}
    if not usable:
        return result
    top = usable[0]
    tied = [h for h in usable if h.bitscore == top.bitscore]
    genera = {refs[h.reference_id].genus for h in tied}
    result["top_reference_ids"] = [h.reference_id for h in tied]
    if len(genera) != 1:
        return {**result, "reason": "ambiguous_genera"}
    genus = next(iter(genera))
    competitor = max((h.identity_bp for h in usable if refs[h.reference_id].genus != genus), default=0)
    if top.identity_bp < rule["min_identity_bp"] or top.identity_bp - competitor < rule["min_other_genus_margin_bp"]:
        return {**result, "reason": "weak_or_ambiguous_similarity"}
    return {**result, "level": "genus_only", "genus": genus, "reason": "catalogue_genus_compatibility"}


def evaluate(queries: list[Specimen], hits: dict[str, list[Hit]], refs: dict[str, Specimen], rule: dict, *, leave_species_out: bool = False) -> dict:
    counts = Counter(total=len(queries), genus_only=0, genus_errors=0, insufficient=0, species_calls=0, species_errors=0, species_absent=0)
    species_in_refs = {s.species for s in refs.values()}
    for q in queries:
        selected = [h for h in hits.get(q.processid, []) if not leave_species_out or refs[h.reference_id].species != q.species]
        result = conclude(q, selected, refs, rule)
        counts[result["level"]] += 1
        counts["genus_errors"] += result["level"] == "genus_only" and result["genus"] != q.genus
        counts["species_absent"] += leave_species_out or q.species not in species_in_refs
    return {**dict(counts), "abstention_rate": counts["insufficient"] / counts["total"] if counts["total"] else None, "genus_error_rate_among_calls": counts["genus_errors"] / counts["genus_only"] if counts["genus_only"] else None, "species_error_rate_among_calls": None}


def calibrate(specimens: list[Specimen], hits: dict[str, list[Hit]]) -> dict:
    refs = {s.processid: s for s in specimens if s.role == "reference"}
    queries = [s for s in specimens if s.role == "calibration"]
    trials = []
    for threshold in (9000, 9200, 9400, 9600, 9800):
        for margin in (0, 100, 200):
            rule = {"min_identity_bp": threshold, "min_coverage_bp": 9500, "min_other_genus_margin_bp": margin, "min_length": 400, "max_n_fraction": 0.05, "species_calling": "disabled"}
            seen = evaluate(queries, hits, refs, rule)
            absent = evaluate(queries, hits, refs, rule, leave_species_out=True)
            trials.append({"rule": rule, "seen": seen, "leave_species_out": absent})
    safe = [t for t in trials if not t["seen"]["genus_errors"] and not t["leave_species_out"]["genus_errors"] and t["seen"]["genus_only"] >= 10 and t["leave_species_out"]["genus_only"] >= 10]
    if not safe:
        raise ValueError("No conservative genus rule supported by calibration")
    # Maximum combined coverage; tie goes to stricter identity, then margin.
    chosen = max(safe, key=lambda t: (t["seen"]["genus_only"] + t["leave_species_out"]["genus_only"], t["rule"]["min_identity_bp"], t["rule"]["min_other_genus_margin_bp"]))
    return {"chosen_rule": chosen["rule"], "selection": "max calls with zero observed train-calibration errors, >=10 calls in each mode; tie: stricter identity, then margin", "trials": trials, "limitation": "Small selected genera; zero observed errors is not a confidence guarantee. Leave-species-out uses no test labels or threshold tuning."}


def comparison_projection(hit: Hit, reference: Specimen) -> dict:
    return {"reference_id": reference.processid, "source_split": reference.source_split,
            "genus": reference.genus, "species_label": reference.species,
            "identity_bp": hit.identity_bp, "query_coverage_bp": hit.coverage_bp,
            "identical_columns": hit.identical, "alignment_columns": hit.alignment_length}


def evidence_pages(query: Specimen, candidates: list[dict]) -> dict[str, list[str]]:
    """Generate both languages from the same validated comparative facts."""
    first, second = candidates
    pct = lambda value: f"{value / 100:.2f}%"
    return {
        "en": [f"Public COI DNA from Canada.\n{query.processid}",
               f"{len(query.sequence)} bases from a real archive.\nCompare the references.",
               f"1: {first['species_label']}\n{first['reference_id']}",
               f"Match: {pct(first['identity_bp'])}\nQuery covered: {pct(first['query_coverage_bp'])}",
               f"2: {second['species_label']}\n{second['reference_id']}",
               f"Match: {pct(second['identity_bp'])}\nQuery covered: {pct(second['query_coverage_bp'])}",
               f"Two close species matches.\nBoth are {query.genus}.",
               "Its species has no reference.\nSimilarity is not certainty.",
               f"Genus {query.genus} fits\nthis small catalogue only."],
        "pt": [f"DNA COI público do Canadá.\n{query.processid}",
               f"{len(query.sequence)} bases de um acervo real.\nCompare as referências.",
               f"1: {first['species_label']}\n{first['reference_id']}",
               f"Identidade: {pct(first['identity_bp'])}\nCobertura: {pct(first['query_coverage_bp'])}",
               f"2: {second['species_label']}\n{second['reference_id']}",
               f"Identidade: {pct(second['identity_bp'])}\nCobertura: {pct(second['query_coverage_bp'])}",
               f"Duas espécies, valores próximos.\nAmbas são {query.genus}.",
               "Sua espécie não tem referência.\nSemelhança não é certeza.",
               f"O gênero {query.genus} combina\napenas neste pequeno catálogo."],
    }


def verify_package(directory: Path) -> dict:
    """Refuse unsupported catalogues, changed products, and inconsistent claims.

    Hashes establish accidental-change integrity, not author authentication.
    No arbitrary paths from a manifest are read.
    """
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest.get("schema") != "helix.study-manifest.v1" or type(manifest.get("edition")) is not int or manifest["edition"] != 1 or manifest.get("study_id") != STUDY_ID:
        raise ValueError("Unsupported study manifest or edition")
    if manifest["source"]["sha256"] != SOURCE_SHA256 or manifest["source"]["revision"] != REVISION:
        raise ValueError("Unsupported public source")
    names = {"specimens.jsonl", "selection.json", "calibration.json", "result.json", "package.json"}
    if set(manifest["products"]) != names:
        raise ValueError("Unexpected catalogue products")
    for name in names:
        if sha256_file(directory / name) != manifest["products"][name]:
            raise ValueError(f"Study product integrity failed: {name}")
    package = json.loads((directory / "package.json").read_text())
    result = json.loads((directory / "result.json").read_text())
    if package.get("schema") != "helix.study-package.v1" or package.get("edition") != 1 or package.get("study_id") != STUDY_ID or package.get("result_sha256") != manifest["products"]["result.json"]:
        raise ValueError("Unsupported package or detached result")
    if result.get("schema") != "helix.scientific-result.v1" or result.get("claim_kind") != "computed" or result.get("study_id") != STUDY_ID or result["rule"]["species_calling"] != "disabled":
        raise ValueError("Unsupported scientific claim")
    specimens = read_subset(directory / "specimens.jsonl")
    by_id = {s.processid: s for s in specimens}
    if len(by_id) != len(specimens) or len(specimens) > 1000:
        raise ValueError("Invalid specimen set")
    _, audit = audit_duplicates(specimens)
    if audit["removed"]:
        raise ValueError("Catalogue contains sequence leakage")
    results = {r["specimen_id"]: r for r in result["queries"]}
    if len(package["cases"]) != 1:
        raise ValueError("Edition 1 contains exactly one reviewed native case")
    for case in package["cases"]:
        query, reference = by_id[case["specimen_id"]], by_id[case["top_reference_id"]]
        if query.role != "test_unseen" or reference.role != "reference" or query.processid == reference.processid:
            raise ValueError("Invalid case partitions")
        if query.species in {s.species for s in specimens if s.role == "reference"}:
            raise ValueError("Unseen case species unexpectedly present")
        row = results[query.processid]
        hit = Hit(**row["best_alignment"])
        if hit.query_id != query.processid or hit.reference_id != reference.processid:
            raise ValueError("Case alignment has a different query or reference")
        validate_alignment(hit, query.sequence, reference.sequence)
        for field in ("identity_bp",):
            if type(case[field]) is not int or case[field] != getattr(hit, field):
                raise ValueError("Case metric differs from scientific result")
        if type(case["query_coverage_bp"]) is not int or case["query_coverage_bp"] != hit.coverage_bp or case["sequence_length"] != len(query.sequence):
            raise ValueError("Case coverage or sequence length differs")
        if case["recommended_conclusion"] != "genus_only" or case["genus"] != row["conclusion"]["genus"] or case["genus"] != query.genus:
            raise ValueError("Case conclusion differs from supported result")
        if case["allowed_conclusions"] != ["species", "genus_only", "insufficient"] or case["hypothesis_choices"] != case["allowed_conclusions"]:
            raise ValueError("Unsupported player choices")
        if case["consequence"] != {"kind": "fictional_rule", "record_any_choice": True, "reward_correctness_required": False}:
            raise ValueError("Unsupported game consequence")
        comparisons = result["reviewed_comparisons"]
        if comparisons["specimen_id"] != query.processid or len(comparisons["candidates"]) != 2:
            raise ValueError("Invalid comparative scientific result")
        projected = []
        for comparison in comparisons["candidates"] + [comparisons["best_other_genus"]]:
            aligned = Hit(**comparison["alignment"])
            subject = by_id[aligned.reference_id]
            if aligned.query_id != query.processid or aligned.reference_id == query.processid or subject.role != "reference" or subject.source_split != "train":
                raise ValueError("Invalid comparison partition or self-match")
            if comparison["species_label"] != subject.species or comparison["genus"] != subject.genus or aligned.coverage_bp < result["rule"]["min_coverage_bp"]:
                raise ValueError("Comparison taxonomy or coverage mismatch")
            validate_alignment(aligned, query.sequence, subject.sequence)
            projected.append(comparison_projection(aligned, subject))
        if projected[:2] != case["reference_candidates"] or projected[0]["reference_id"] != case["top_reference_id"]:
            raise ValueError("Native candidates differ from scientific alignments")
        if len({p["species_label"] for p in projected[:2]}) != 2 or any(p["genus"] != query.genus for p in projected[:2]) or projected[2]["genus"] == query.genus:
            raise ValueError("Comparisons do not establish two species and another genus")
        if case["pages"] != evidence_pages(query, projected[:2]):
            raise ValueError("Native text differs from validated comparative facts")
        if set(case["pages"]) != {"en", "pt"} or set(case["feedback"]) != {"en", "pt"}:
            raise ValueError("Incomplete localization")
        for pages in case["pages"].values():
            if len(pages) != 9 or any(len(p.splitlines()) != 2 or any(len(line) > 40 for line in p.splitlines()) for p in pages):
                raise ValueError("Unbounded native evidence")
        if sum(len(page) + 1 for pages in case["pages"].values() for page in pages) > 900:
            raise ValueError("Native evidence exceeds 900 encoded bytes")
    return package
