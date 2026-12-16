"""Immutable six-case COI teaching edition; no new inference or calibration.

All sequences are unchanged public records. This post-evaluation curation is
teaching material, never another benchmark or species-identification model.
"""
from __future__ import annotations

import copy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import shutil

from science.barcode import (
    Hit, Specimen, STUDY_ID, audit_duplicates, comparison_projection, conclude,
    read_blast, read_subset, sha256_file, write_json,
)

EDITION_2_PACKAGE_SHA256 = "ca8171453ce02c7db38e6575740a0de77f5053e71738d185ed40985cb3d1773f"
EDITION_1_PACKAGE_SHA256 = "99a9f833f889143d1a65ee15df21a6332294ee010b0e3b271197ad5041f3dbc2"
BASE_PINS = {
    "manifest.json": "ad05b90a5bc16b6a9f2348bcd588f7a0a8abbd3d81c73897a36fc613cb8ad5b5",
    "package.json": EDITION_1_PACKAGE_SHA256,
    "result.json": "1a4750ea97c8ba15353f9c06aa9e3b0a97d0dc9c2ccefcdac4de07a1c287b2bd",
    "specimens.jsonl": "a14a0a324ac118c60d59cae6ca89ffc8e406b99c442b9289e3b6893e72e82391",
    "selection.json": "d3a7a3a5033549544be585d9b8e11b6a79fa61c1de5b379fb42bd636ab78b35a",
    "calibration.json": "15f358d7ff33f20c8484cdd84a425222ff84b0c2e41290d26160e4a4f39cac2d",
    "ATTRIBUTION.md": "122a35aadd50e95aa4936aba31b98ea16121e535124befe0f4e244367692cc4b",
    "toolchain.json": "5a2970b3007c2fa9b152e53d65a9daaa9ab3a2e0fb0edaf59b1383b45b607ecc",
}
BASE_COPY = {name: ("edition1-" + name if name in {"manifest.json", "package.json", "result.json", "ATTRIBUTION.md"} else name)
             for name in BASE_PINS}
SOURCE_ALIGNMENT_SHA256 = "574bea550358c1d561018f8572dcbb4c9dcaddd1c0f9f9dd35271b26fa90c436"
REVIEWED_ALIGNMENT_SHA256 = "1912ae0e4950e9365b046d5e85873a76ef1a145bdb0a13a25b851235433b0bef"
RULE = {"max_n_fraction": 0.05, "min_coverage_bp": 9500,
        "min_identity_bp": 9000, "min_length": 400,
        "min_other_genus_margin_bp": 200, "species_calling": "disabled"}
CHOICES = ["species", "genus_only", "insufficient"]
CONSEQUENCE = {"kind": "fictional_rule", "record_any_choice": True, "reward_correctness_required": False}
CASE_SPECS = (
    ("barcode-01", "LALPA213-10", "genus_only", "1: Shared genus", "1: Mesmo gênero"),
    ("barcode-02", "CNFNS148-14", "high_similarity", "2: A close match", "2: DNA semelhante"),
    ("barcode-03", "CNKJM2091-14", "high_similarity", "3: Match limits", "3: Limites do DNA"),
    ("barcode-04", "CNNHB1771-14", "ambiguous", "4: Mixed clues", "4: Pistas ambíguas"),
    ("barcode-05", "RRMFG2658-15", "inadequate_reference", "5: Missing reference", "5: Falta referência"),
    ("barcode-06", "CNGBC759-13", "insufficient_sequence", "6: Unknown bases", "6: Bases incertas"),
)
PRODUCTS = set(BASE_COPY.values()) | {"alignments.tsv", "result.json", "package.json", "ATTRIBUTION.md"}


def _attribution(directory: Path) -> str:
    return (directory / "edition1-ATTRIBUTION.md").read_text().replace(
        "# Canadian COI study, edition 1", "# Canadian COI study, edition 2", 1
    ) + ("\nEdition 2 reuses the unchanged edition 1 specimen set, partitions and fixed\n"
         "calibration rule. Six cases were curated after evaluation: three genus\n"
         "comparisons and three abstentions (ambiguity, weak reference similarity,\n"
         "and unknown sequence bases). Species calls remain disabled. The original\n"
         "barcode-01 fields are preserved; no sequence was truncated or edited.\n"
         "The original edition 1 attribution is retained separately, byte for byte.\n")


def _read(path: Path) -> dict:
    return json.loads(path.read_text())


def _pct(bp: int) -> str:
    return f"{bp / 100:.2f}%"


def _facts(specimens: list[Specimen], hits: dict[str, list[Hit]], baseline: dict) -> dict:
    by_id = {s.processid: s for s in specimens}
    refs = {s.processid: s for s in specimens if s.role == "reference"}
    source_rows = {q["specimen_id"]: q for q in baseline["queries"]}
    queries = []
    for case_id, specimen_id, category, _, _ in CASE_SPECS:
        q, hs = by_id[specimen_id], hits[specimen_id]
        if q.role not in {"test", "test_unseen"} or q.processid in refs:
            raise ValueError("Cases require held-out source specimens")
        if len({h.reference_id for h in hs}) != len(hs):
            raise ValueError("More than one HSP per query/reference pair")
        call = conclude(q, hs, refs, RULE)
        adequate = [h for h in hs if h.coverage_bp >= RULE["min_coverage_bp"]]
        top = adequate[0]
        # This is the maximum-identity competitor used by the frozen rule,
        # not necessarily the other genus with greatest BLAST bit score.
        other = max((h for h in adequate if refs[h.reference_id].genus != refs[top.reference_id].genus),
                    key=lambda h: (h.identity_bp, h.bitscore, h.coverage_bp, h.reference_id))
        if source_rows[q.processid]["conclusion"] != call or source_rows[q.processid]["best_alignment"] != asdict(hs[0]):
            raise ValueError("Recomputed case differs from retained edition 1 evaluation")
        if source_rows[q.processid]["alignment_count"] != len(hs):
            raise ValueError("Incomplete retained retrieval output")
        selected = []
        for hit in (hs[0], top, other):
            if hit.reference_id not in [s["reference_id"] for s in selected]:
                selected.append({**comparison_projection(hit, refs[hit.reference_id]), "alignment": asdict(hit)})
        queries.append({
            "case_id": case_id, "specimen_id": specimen_id, "category": category,
            "role": q.role, "source_split": q.source_split,
            "source_species_label": q.species, "source_genus_label": q.genus,
            "sequence_length": len(q.sequence), "n_bases": q.sequence.count("N"),
            "n_fraction": q.sequence.count("N") / len(q.sequence),
            "sequence_sha256": hashlib.sha256(q.sequence.encode()).hexdigest(),
            "transformation": "none; source sequence unchanged",
            "species_present_in_reference": q.species in {r.species for r in refs.values()},
            "conclusion": call, "best_alignment": asdict(hs[0]),
            "best_score_ties": [asdict(h) for h in hs if h.bitscore == hs[0].bitscore],
            "best_coverage_eligible_alignment": asdict(top),
            "highest_identity_other_genus": asdict(other),
            "other_genus_margin_bp": top.identity_bp - other.identity_bp,
            "alignment_count": len(hs), "reviewed_comparisons": selected,
        })
    if [q["conclusion"]["level"] for q in queries] != ["genus_only"] * 3 + ["insufficient"] * 3:
        raise ValueError("Reviewed teaching outcomes changed")
    ambiguous, inadequate, insufficient = queries[3:]
    if not (ambiguous["other_genus_margin_bp"] < RULE["min_other_genus_margin_bp"]
            and ambiguous["best_alignment"]["coverage_bp"] < RULE["min_coverage_bp"]
            and ambiguous["best_coverage_eligible_alignment"]["identity_bp"] < RULE["min_identity_bp"]):
        raise ValueError("Ambiguity must retain its coverage and low-identity limitations")
    if inadequate["species_present_in_reference"] or inadequate["best_coverage_eligible_alignment"]["identity_bp"] >= RULE["min_identity_bp"]:
        raise ValueError("Missing-reference case is not supported")
    if insufficient["n_fraction"] <= RULE["max_n_fraction"]:
        raise ValueError("Insufficient-sequence case requires observed unknown bases")
    return {"schema": "helix.scientific-result.v1", "study_id": STUDY_ID, "edition": 2,
            "claim_kind": "computed", "method": baseline["method"], "units": baseline["units"],
            "rule": copy.deepcopy(RULE), "benchmark": baseline["benchmark"],
            "benchmark_scope": "Unchanged edition 1 held-out evaluation; selected teaching cases are not a new benchmark.",
            "source_result_sha256": BASE_PINS["result.json"], "source_full_alignments_sha256": SOURCE_ALIGNMENT_SHA256,
            "queries": queries,
            "limitations": [
                "Species calls remain disabled, even at 100% aligned identity.",
                "The first three results establish compatibility only within this small reference catalogue.",
                "Teaching cases were selected after evaluation; they do not estimate predictive accuracy.",
                "The two 100% queries are substrings of longer reference sequences; they are distinct IDs, not independent species validation.",
                "The ambiguous case fails coverage for its highest-score hit and identity plus margin for coverage-eligible hits; it is not a pure top-score tie.",
                "No adequate reference means the fixed rule cannot support a call; it does not mean the genus is absent.",
                "BLAST includes N/N among identical alignment columns; unknown bases still fail the independent sequence-quality gate.",
                "Source labels are not independently reidentified vouchers; identity is not a species probability.",
                "All sequences are unchanged public Canadian COI archive records, not DNA collected in the fictional world.",
            ]}


def _new_pages(row: dict) -> dict[str, list[str]]:
    first = row["best_alignment"]
    top = row["best_coverage_eligible_alignment"]
    other = row["highest_identity_other_genus"]
    n, length = row["n_bases"], row["sequence_length"]
    result = {
        "en": [f"Public Canadian COI archive.\n{row['specimen_id']}",
               f"{length} bases; {n} unknown bases.\nUnchanged source DNA.",
               f"Highest-score reference:\n{first['reference_id']}",
               f"Match: {_pct(first['identity_bp'])}\nQuery covered: {_pct(first['coverage_bp'])}"],
        "pt": [f"Acervo público COI do Canadá.\n{row['specimen_id']}",
               f"{length} bases; {n} bases incertas.\nDNA original, sem alteração.",
               f"Referência de maior escore:\n{first['reference_id']}",
               f"Identidade: {_pct(first['identity_bp'])}\nCobertura: {_pct(first['coverage_bp'])}"],
    }
    category = row["category"]
    if category == "high_similarity":
        genus = row["conclusion"]["genus"]
        result["en"] += [f"Genus {genus} fits\nthis small catalogue only.",
                         "A perfect aligned match alone\ndoes not establish species.",
                         "Species calls stay disabled.\nMore similarity is not certainty."]
        result["pt"] += [f"O gênero {genus} combina\napenas neste pequeno catálogo.",
                         "Alinhar com identidade total\nnão identifica a espécie.",
                         "Espécie não é uma conclusão.\nSemelhança não é certeza."]
    elif category == "ambiguous":
        margin = row["other_genus_margin_bp"] / 100
        result["en"] += [f"Coverage needs {_pct(RULE['min_coverage_bp'])}.\nThe closest hit falls short.",
                         f"Broader hit: {top['reference_id']}\nSimulium: {_pct(top['identity_bp'])}",
                         f"Other hit: {other['reference_id']}\nParakiefferiella: {_pct(other['identity_bp'])}",
                         f"Only {margin:.2f} points apart.\nThe rule needs 2.00 points.",
                         "Both are below 90.00% identity.\nThe genus remains unresolved."]
        result["pt"] += [f"Cobertura exige {_pct(RULE['min_coverage_bp'])}.\nA melhor pista cobre pouco.",
                         f"Mais bases: {top['reference_id']}\nSimulium: {_pct(top['identity_bp'])}",
                         f"Outra: {other['reference_id']}\nParakiefferiella: {_pct(other['identity_bp'])}",
                         f"Apenas {margin:.2f} ponto de diferença.\nA regra exige 2.00 pontos.",
                         "Ambas abaixo de 90.00%.\nO gênero continua incerto."]
    elif category == "inadequate_reference":
        result["en"] += ["Its species has no reference.\nSome Bombus references exist.",
                         f"The rule needs {_pct(RULE['min_identity_bp'])}.\nThe best eligible hit is too weak.",
                         "A catalogue gap is possible.\nThe genus remains unresolved."]
        result["pt"] += ["Sua espécie não tem referência.\nHá outras referências Bombus.",
                         f"A regra exige {_pct(RULE['min_identity_bp'])}.\nO melhor valor é insuficiente.",
                         "O acervo pode ter uma lacuna.\nO gênero continua incerto."]
    else:
        percent = 100 * row["n_fraction"]
        result["en"] += [f"Unknown bases: {percent:.2f}%\nThe fixed limit is 5.00%.",
                         "BLAST counts N/N as matches.\nUnknown bases remain unknown.",
                         "A high match cannot fix that.\nBetter sequence data is needed."]
        result["pt"] += [f"Bases incertas: {percent:.2f}%\nO limite fixo é 5.00%.",
                         "BLAST conta N/N como iguais.\nEssas bases seguem incertas.",
                         "Alta identidade não resolve.\nPrecisamos de DNA mais legível."]
    return result


def _feedback(row: dict) -> dict:
    if row["conclusion"]["level"] == "genus_only":
        return {"en": {"species": "Species calls stay disabled.\nThis match supports genus only.",
                       "genus_only": "The genus fits this catalogue.\nSpecies still needs evidence.",
                       "insufficient": "Caution is a valid conclusion.\nThe genus comparison is a clue."},
                "pt": {"species": "Espécie não é uma conclusão.\nA pista sustenta apenas gênero.",
                       "genus_only": "O gênero combina no catálogo.\nEspécie exige mais evidência.",
                       "insufficient": "A cautela é uma conclusão válida.\nO gênero oferece uma pista."}}
    detail = {
        "ambiguous": ("Coverage and weak matches limit it.", "Cobertura e semelhança limitam."),
        "inadequate_reference": ("The reference match is too weak.", "A referência é pouco semelhante."),
        "insufficient_sequence": ("Too many bases remain unknown.", "Muitas bases seguem incertas."),
    }[row["category"]]
    return {"en": {"species": "This cannot establish species.\n" + detail[0],
                   "genus_only": "A genus call needs more evidence.\n" + detail[0],
                   "insufficient": "The evidence is insufficient.\n" + detail[0]},
            "pt": {"species": "Não podemos concluir espécie.\n" + detail[1],
                   "genus_only": "Gênero exige mais evidência.\n" + detail[1],
                   "insufficient": "A evidência é insuficiente.\n" + detail[1]}}


def _package(result: dict, edition1: dict, result_hash: str) -> dict:
    cases = []
    for spec, row in zip(CASE_SPECS, result["queries"], strict=True):
        case_id, _, category, title_en, title_pt = spec
        if case_id == "barcode-01":
            case = copy.deepcopy(edition1["cases"][0])
        else:
            h = row["best_alignment"]
            first = row["reviewed_comparisons"][0]
            case = {"case_id": case_id, "specimen_id": row["specimen_id"],
                    "source_split": row["source_split"], "sequence_length": row["sequence_length"],
                    "marker": "COI", "top_reference_id": h["reference_id"],
                    "reference_species_label": first["species_label"],
                    "genus": row["conclusion"]["genus"], "source_species_label": row["source_species_label"],
                    "identity_bp": h["identity_bp"], "query_coverage_bp": h["coverage_bp"],
                    "identical_columns": h["identical"], "alignment_columns": h["alignment_length"],
                    "recommended_conclusion": row["conclusion"]["level"],
                    "allowed_conclusions": CHOICES.copy(), "hypothesis_choices": CHOICES.copy(),
                    "consequence": copy.deepcopy(CONSEQUENCE), "transformation": row["transformation"],
                    "review": {"selection": "Explicit post-evaluation teaching curation; no threshold tuning.",
                               "species_absent_from_reference": not row["species_present_in_reference"],
                               "sequence_sha256": row["sequence_sha256"]},
                    "reference_candidates": [{k: v for k, v in c.items() if k != "alignment"}
                                             for c in row["reviewed_comparisons"]],
                    "pages": _new_pages(row), "feedback": _feedback(row)}
        h = row["best_alignment"]
        short = {
            "genus_only": (f"Genus {row['conclusion']['genus']} fits.", f"Gênero {row['conclusion']['genus']} compatível."),
            "high_similarity": (f"Genus {row['conclusion']['genus']} only.", f"Apenas gênero {row['conclusion']['genus']}."),
            "ambiguous": ("Genus remains unresolved.", "Gênero ainda incerto."),
            "inadequate_reference": ("No supported genus call.", "Gênero não sustentado."),
            "insufficient_sequence": ("Too many unknown bases.", "Muitas bases incertas."),
        }[category]
        case.update(title={"en": title_en, "pt": title_pt}, category=category,
                    short_evidence={"en": f"Match {_pct(h['identity_bp'])}; cover {_pct(h['coverage_bp'])}.\n{short[0]}",
                                    "pt": f"Ident. {_pct(h['identity_bp'])}; cob. {_pct(h['coverage_bp'])}.\n{short[1]}"})
        cases.append(case)
    return {"schema": "helix.study-package.v1", "study_id": STUDY_ID, "edition": 2,
            "result_sha256": result_hash, "question": copy.deepcopy(edition1["question"]),
            "source_short": edition1["source_short"], "cases": cases}


def _manifest(directory: Path) -> dict:
    previous = _read(directory / "edition1-manifest.json")
    return {"schema": "helix.study-manifest.v1", "study_id": STUDY_ID, "edition": 2,
            "question": previous["question"], "source": previous["source"],
            "selection": previous["selection"], "tools": previous["tools"],
            "teaching_curation": {"case_ids": [s[0] for s in CASE_SPECS],
                "specimen_ids": [s[1] for s in CASE_SPECS],
                "timing": "Post-evaluation; original benchmark, calibration, thresholds and partitions unchanged.",
                "transformations": "None. Natural N-containing data demonstrates insufficiency; no didactic truncation.",
                "species_calling": "disabled",
                "preserved_case": "barcode-01 retains all edition 1 fields and semantics, with display metadata added."},
            "provenance": {"edition1_manifest_sha256": BASE_PINS["manifest.json"],
                           "source_full_alignments_sha256": SOURCE_ALIGNMENT_SHA256,
                           "retention": "alignments.tsv is every original HSP row for the six selected query IDs, in original order."},
            "products": {name: sha256_file(directory / name) for name in sorted(PRODUCTS)}}


def prepare_package(source: Path, alignments: Path, destination: Path) -> dict:
    """Write a new directory only, checking original immutable inputs first."""
    for name, expected in BASE_PINS.items():
        if sha256_file(source / name) != expected:
            raise ValueError(f"Edition 1 source changed: {name}")
    if sha256_file(alignments) != SOURCE_ALIGNMENT_SHA256:
        raise ValueError("Original alignment output changed")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Refusing to overwrite a catalogue; choose a new output directory")
    destination.mkdir(parents=True, exist_ok=True)
    for name, target in BASE_COPY.items():
        shutil.copyfile(source / name, destination / target)
    (destination / "ATTRIBUTION.md").write_text(_attribution(destination))
    ids = {spec[1].encode() for spec in CASE_SPECS}
    with alignments.open("rb") as reader, (destination / "alignments.tsv").open("wb") as writer:
        for line in reader:
            if line.split(b"\t", 1)[0] in ids:
                writer.write(line)
    specimens = read_subset(destination / "specimens.jsonl")
    hits = read_blast(destination / "alignments.tsv", specimens)
    result = _facts(specimens, hits, _read(destination / "edition1-result.json"))
    write_json(destination / "result.json", result)
    package = _package(result, _read(destination / "edition1-package.json"), sha256_file(destination / "result.json"))
    write_json(destination / "package.json", package)
    write_json(destination / "manifest.json", _manifest(destination))
    return package


def verify_package(directory: Path) -> dict:
    """Validate frozen inputs, all retained alignments, outcomes and EN/PT text.

    Public hashes prevent silent edition changes, not malicious authentication.
    Every product name is allowlisted; package prose is regenerated from facts.
    """
    manifest = _read(directory / "manifest.json")
    if (manifest.get("schema") != "helix.study-manifest.v1" or manifest.get("study_id") != STUDY_ID
            or type(manifest.get("edition")) is not int or manifest["edition"] != 2
            or set(manifest.get("products", {})) != PRODUCTS):
        raise ValueError("Unsupported edition 2 manifest")
    for name, expected in BASE_PINS.items():
        if sha256_file(directory / BASE_COPY[name]) != expected:
            raise ValueError("Changed frozen edition 1 input")
    for name in PRODUCTS:
        if sha256_file(directory / name) != manifest["products"][name]:
            raise ValueError(f"Catalogue product integrity failed: {name}")
    if sha256_file(directory / "alignments.tsv") != REVIEWED_ALIGNMENT_SHA256:
        raise ValueError("Retained reviewed alignments changed")
    if _read(directory / "calibration.json")["chosen_rule"] != RULE:
        raise ValueError("Frozen calibration rule changed")
    if (directory / "ATTRIBUTION.md").read_text() != _attribution(directory):
        raise ValueError("Edition 2 attribution changed")
    specimens = read_subset(directory / "specimens.jsonl")
    if len(specimens) != 769 or len({s.processid for s in specimens}) != 769 or audit_duplicates(specimens)[1]["removed"]:
        raise ValueError("Specimen count, unique IDs or leakage audit failed")
    hits = read_blast(directory / "alignments.tsv", specimens)
    if set(hits) != {spec[1] for spec in CASE_SPECS}:
        raise ValueError("Unexpected selected queries")
    computed = _facts(specimens, hits, _read(directory / "edition1-result.json"))
    if computed != _read(directory / "result.json"):
        raise ValueError("Scientific facts differ from retained original alignments")
    expected = _package(computed, _read(directory / "edition1-package.json"), sha256_file(directory / "result.json"))
    package = _read(directory / "package.json")
    if package != expected or sha256_file(directory / "package.json") != EDITION_2_PACKAGE_SHA256:
        raise ValueError("Immutable edition 2 content changed")
    if manifest != _manifest(directory):
        raise ValueError("Manifest provenance changed")
    return package
