#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["biopython==1.85", "numpy==2.2.6"]
# ///
"""Prepare a pinned public barcode study; no API keys, models, or emulator I/O.

Run `uv run scripts/prepare-barcode-study.py --help`. External binaries are
explicit, version checked, and run with bounded timeouts in an isolated folder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import Bio
from Bio import Align, SeqIO
from Bio.Seq import Seq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from science.barcode import (  # noqa: E402
    BLAST_FIELDS, REVISION, SOURCE_SHA256, SOURCE_URL, STUDY_ID,
    calibrate, comparison_projection, conclude, evaluate, evidence_pages, read_blast, select_subset,
    sha256_file, stable_rank, write_fasta, write_json, write_subset,
)


def run(command: list[str], work: Path, log: list[dict], *, timeout: int = 120) -> str:
    result = subprocess.run(command, cwd=work, text=True, capture_output=True, check=True, timeout=timeout)
    log.append({"command": [Path(command[0]).name, *command[1:]], "stdout": result.stdout, "stderr": result.stderr})
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("artifacts/science/caninv-v1/source/CanInv_metadata.csv"))
    parser.add_argument("--download", action="store_true", help="Explicitly fetch the pinned 676 MB public source if absent")
    parser.add_argument("--output", type=Path, default=Path("data/science/barcode-v1"))
    parser.add_argument("--work", type=Path, default=Path("artifacts/science/caninv-v1/analysis"))
    parser.add_argument("--blast-dir", type=Path, default=Path("artifacts/science/tools/ncbi-blast-2.17.0+/bin"))
    parser.add_argument("--seqkit", type=Path, default=Path("artifacts/science/tools/seqkit"))
    args = parser.parse_args()
    if not args.source.exists() and args.download:
        args.source.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.source.with_suffix(".part")
        urllib.request.urlretrieve(SOURCE_URL, temporary)
        if sha256_file(temporary) != SOURCE_SHA256:
            raise ValueError("Downloaded source failed SHA-256")
        temporary.replace(args.source)
    specimens, selection = select_subset(args.source)
    args.output.mkdir(parents=True, exist_ok=True)
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    refs = {s.processid: s for s in specimens if s.role == "reference"}
    queries = [s for s in specimens if s.role != "reference"]
    write_subset(args.output / "specimens.jsonl", specimens)
    write_json(args.output / "selection.json", selection)
    write_fasta(work / "reference.fasta", refs.values())
    write_fasta(work / "queries.fasta", queries)
    write_fasta(work / "all.fasta", specimens)
    log: list[dict] = []
    blastn = str((args.blast_dir / "blastn").resolve())
    makeblastdb = str((args.blast_dir / "makeblastdb").resolve())
    seqkit = str(args.seqkit.resolve())
    blast_version = run([blastn, "-version"], work, log).strip()
    seqkit_version = run([seqkit, "version"], work, log).strip()
    if not blast_version.startswith("blastn: 2.17.0+") or seqkit_version != "seqkit v2.10.1" or Bio.__version__ != "1.85":
        raise ValueError("Scientific tool versions differ from frozen recipe")
    stats = run([seqkit, "stats", "-T", "all.fasta", "reference.fasta", "queries.fasta"], work, log)
    (work / "seqkit-stats.tsv").write_text(stats)
    run([seqkit, "rmdup", "-s", "-o", "seqkit-deduplicated.fasta", "-D", "seqkit-duplicate-groups.tsv", "all.fasta"], work, log)
    parsed = list(SeqIO.parse(work / "all.fasta", "fasta"))
    deduplicated = list(SeqIO.parse(work / "seqkit-deduplicated.fasta", "fasta"))
    if len(parsed) != len(specimens) or len(deduplicated) != len(specimens):
        raise ValueError("Biopython/SeqKit count or reverse-complement audit disagrees")
    for record, specimen in zip(parsed, specimens, strict=True):
        if str(record.seq) != specimen.sequence or str(Seq(specimen.sequence).reverse_complement()) != specimen.sequence.translate(str.maketrans("ACGTN", "TGCAN"))[::-1]:
            raise ValueError("Biopython independent sequence check failed")
    run([makeblastdb, "-in", "reference.fasta", "-dbtype", "nucl", "-parse_seqids", "-out", "reference"], work, log)
    # All references are eligible as targets; no first-hit truncation. Retain one
    # best HSP per pair and document that coverage is for that HSP, not a union.
    blast_command = [blastn, "-task", "blastn", "-query", "queries.fasta", "-db", "reference", "-out", "alignments.tsv", "-outfmt", "6 " + BLAST_FIELDS, "-evalue", "0.000001", "-word_size", "11", "-reward", "2", "-penalty", "-3", "-gapopen", "5", "-gapextend", "2", "-dust", "no", "-soft_masking", "false", "-strand", "both", "-max_hsps", "1", "-max_target_seqs", str(len(refs)), "-num_threads", "1"]
    run(blast_command, work, log, timeout=300)
    hits = read_blast(work / "alignments.tsv", specimens)
    calibration = calibrate(specimens, hits)
    rule = calibration["chosen_rule"]
    # Freeze a separate calibration product BEFORE reading the final outcomes.
    write_json(args.output / "calibration.json", calibration)
    final = {role: evaluate([q for q in queries if q.role == role], hits, refs, rule) for role in ("validation", "test", "test_unseen")}
    records = []
    for q in queries:
        hs = hits.get(q.processid, [])
        call = conclude(q, hs, refs, rule)
        top_score = hs[0].bitscore if hs else None
        records.append({"specimen_id": q.processid, "role": q.role, "source_species_label": q.species, "source_genus_label": q.genus, "sequence_length": len(q.sequence), "n_bases": q.sequence.count("N"), "species_present_in_reference": q.species in {r.species for r in refs.values()}, "conclusion": call, "best_alignment": asdict(hs[0]) if hs else None, "best_score_ties": [asdict(h) for h in hs if h.bitscore == top_score], "alignment_count": len(hs)})
    result = {"schema": "helix.scientific-result.v1", "study_id": STUDY_ID, "claim_kind": "computed", "method": "BLAST+ local nucleotide retrieval; conservative genus compatibility", "units": {"identity_bp": "hundredths of one percent of aligned columns", "coverage_bp": "hundredths of one percent of query bases spanned by one HSP", "sequence_length": "bases", "bitscore": "BLAST bit score"}, "rule": rule, "benchmark": final, "queries": records, "full_alignments_sha256": sha256_file(work / "alignments.tsv"), "limitations": ["No species identification is admitted in edition 1.", "Identity is not a probability that a species is correct.", "Source taxonomic annotations are reference labels, not independently reidentified vouchers.", "A metadata-selected 10-genus subset does not establish accuracy in other taxa or the full dataset.", "One best HSP per pair; BLAST identity includes aligned N/N columns; native case requires N-free query and reference.", "All public data were collected in Canada, not the fictional game region."]}
    # Curate one demonstrative success after the benchmark without altering it.
    candidates = [q for q in queries if q.role == "test_unseen" and len(q.genus) <= 16 and "N" not in q.sequence and conclude(q, hits.get(q.processid, []), refs, rule)["genus"] == q.genus and hits[q.processid][0].gaps == 0 and "N" not in refs[hits[q.processid][0].reference_id].sequence]
    if not candidates:
        raise ValueError("No reviewed, gap-free unseen-species teaching case available")
    query = min(candidates, key=lambda q: stable_rank(q.processid))
    top = next(h for h in hits[query.processid] if h.coverage_bp >= rule["min_coverage_bp"])
    ref = refs[top.reference_id]
    adequate = [h for h in hits[query.processid] if h.coverage_bp >= rule["min_coverage_bp"]]
    second = next(h for h in adequate if refs[h.reference_id].genus == ref.genus and refs[h.reference_id].species != ref.species)
    other_genus = next(h for h in adequate if refs[h.reference_id].genus != ref.genus)
    comparisons = []
    for aligned in (top, second, other_genus):
        subject = refs[aligned.reference_id]
        comparisons.append({"alignment": asdict(aligned), "genus": subject.genus, "species_label": subject.species})
    result["reviewed_comparisons"] = {"specimen_id": query.processid,
        "selection": "Best adequate HSP per distinct species in the top genus, plus best adequate HSP from another genus; ordered by bit score, identity, coverage, ID.",
        "candidates": comparisons[:2], "best_other_genus": comparisons[2]}
    write_json(args.output / "result.json", result)
    aligner = Align.PairwiseAligner(mode="local", match_score=2, mismatch_score=-3, open_gap_score=-7, extend_gap_score=-2)
    pairwise_score = aligner.score(query.sequence, ref.sequence)
    blast_raw_score = 2 * top.identical - 3 * (top.alignment_length - top.identical)
    if pairwise_score != blast_raw_score:
        raise ValueError("Independent Biopython local alignment score differs for reviewed case")
    case = {"case_id": "barcode-01", "specimen_id": query.processid, "source_split": query.source_split, "sequence_length": len(query.sequence), "marker": "COI", "top_reference_id": ref.processid, "reference_species_label": ref.species, "genus": query.genus, "source_species_label": query.species, "identity_bp": top.identity_bp, "query_coverage_bp": top.coverage_bp, "identical_columns": top.identical, "alignment_columns": top.alignment_length, "recommended_conclusion": "genus_only", "allowed_conclusions": ["species", "genus_only", "insufficient"], "hypothesis_choices": ["species", "genus_only", "insufficient"], "consequence": {"kind": "fictional_rule", "record_any_choice": True, "reward_correctness_required": False}, "transformation": "none; source sequence unchanged", "review": {"selection": "lowest seeded hash among correctly retrieved, N-free, gap-free test_unseen cases with genus <=16 characters", "species_absent_from_reference": True, "biopython_local_score": pairwise_score, "blast_recomputed_raw_score": blast_raw_score, "sequence_sha256": hashlib.sha256(query.sequence.encode()).hexdigest()}, "pages": {
    }, "feedback": {"en": {"species": "That goes beyond this evidence.\nIts species lacks a reference.", "genus_only": "The genus fits this catalogue.\nSpecies still needs evidence.", "insufficient": "Caution is a valid conclusion.\nThe genus comparison is a clue."}, "pt": {"species": "Isso vai além desta evidência.\nFalta referência da espécie.", "genus_only": "O gênero combina no catálogo.\nEspécie exige mais evidência.", "insufficient": "A cautela é uma conclusão válida.\nO gênero oferece uma pista."}}}
    case["reference_candidates"] = [comparison_projection(h, refs[h.reference_id]) for h in (top, second)]
    case["pages"] = evidence_pages(query, case["reference_candidates"])
    if sum(len(page) + 1 for pages in case["pages"].values() for page in pages) > 900:
        raise ValueError("Native comparative evidence exceeds 900 bytes")
    package = {"schema": "helix.study-package.v1", "study_id": STUDY_ID, "edition": 1, "result_sha256": sha256_file(args.output / "result.json"), "question": {"en": "What can this catalogue support?", "pt": "O que este catálogo sustenta?"}, "source_short": "CanadianInvertebrates-ML; CC BY 3.0", "cases": [case]}
    for locale in case["pages"].values():
        for page in locale:
            if len(page.splitlines()) != 2 or any(len(line) > 40 for line in page.splitlines()):
                raise ValueError("Unbounded native page")
    write_json(args.output / "package.json", package)
    manifest = {"schema": "helix.study-manifest.v1", "study_id": STUDY_ID, "edition": 1, "question": "At what taxonomic level does a public COI sequence match this bounded reference catalogue?", "source": {"dataset": "bioscan-ml/CanadianInvertebrates-ML", "revision": REVISION, "url": SOURCE_URL, "filename": "CanInv_metadata.csv", "sha256": SOURCE_SHA256, "bytes": args.source.stat().st_size, "license": "CC-BY-3.0", "license_url": "https://creativecommons.org/licenses/by/3.0/", "license_evidence": f"https://huggingface.co/datasets/bioscan-ml/CanadianInvertebrates-ML/blob/{REVISION}/README.md", "attribution": "Millan Arias et al. (2025), BarcodeBERT, arXiv:2311.02401v3; derived from deWaard et al. (2019), doi:10.1038/s41597-019-0320-2", "organism_context": "Public Canadian invertebrate specimens; COI barcode sequences preprocessed by dataset authors", "upstream_transformations": "As described by BarcodeBERT: non-ACGT mapped to N, duplicate removal, trailing N trimming, length and N-fraction filtering."}, "selection": {"seed": "helix-caninv-v1:", "taxa": "First ten SHA-256-ranked genera with >=2 canonical binomial-shaped labels having >=10 train records and >=1 unseen label; first two seen labels and first one unseen label by same hash", "record_caps_per_species": {"train": 30, "val": 5, "test": 10, "test_unseen": 10}, "partition": "SHA-ranked train records at indices divisible by 5 -> calibration, others -> reference; val/test/test_unseen retained; cross-partition canonical duplicates quarantined", "sequence_transformations": "none", "specimens": len(specimens), "genera": len({s.genus for s in specimens}), "species_labels": len({s.species for s in specimens}), "role_counts": dict(sorted(Counter(s.role for s in specimens).items()))}, "tools": {"biopython": Bio.__version__, "blastn": blast_version, "seqkit": seqkit_version, "numpy": "2.2.6"}, "products": {name: sha256_file(args.output / name) for name in ("specimens.jsonl", "selection.json", "calibration.json", "result.json", "package.json")}, "retained_analysis": {name: sha256_file(work / name) for name in ("reference.fasta", "queries.fasta", "alignments.tsv", "seqkit-stats.tsv", "seqkit-duplicate-groups.tsv")}}
    write_json(args.output / "manifest.json", manifest)
    write_json(work / "commands.json", log)
    print(json.dumps({"specimens": len(specimens), "benchmark": final, "case": {key: case[key] for key in ("specimen_id", "genus", "sequence_length", "top_reference_id", "identity_bp", "query_coverage_bp")}}, indent=2))


if __name__ == "__main__":
    main()
