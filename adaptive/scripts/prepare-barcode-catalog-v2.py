#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["biopython==1.85", "numpy==2.2.6"]
# ///
"""Reproduce edition 2 from unchanged retained edition 1 products, offline."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from science.catalog_v2 import CASE_SPECS, prepare_package, verify_package  # noqa: E402
from science.barcode import BLAST_FIELDS, read_subset, sha256_file, write_fasta, write_json  # noqa: E402


def replay(package_dir: Path, work: Path, blast_dir: Path) -> None:
    """Re-run BLAST, reconstruct every top and independently score N-free tops."""
    import Bio
    from Bio import Align

    if Bio.__version__ != "1.85":
        raise ValueError("Independent check requires pinned Biopython 1.85")
    if work.exists() and any(work.iterdir()):
        raise ValueError("Refusing to overwrite retained replay evidence")
    work.mkdir(parents=True, exist_ok=True)
    work = work.resolve()
    blast_dir = blast_dir.resolve()
    specimens = read_subset(package_dir / "specimens.jsonl")
    by_id = {s.processid: s for s in specimens}
    refs = [s for s in specimens if s.role == "reference"]
    selected = {s[1] for s in CASE_SPECS}
    write_fasta(work / "reference.fasta", refs)
    write_fasta(work / "queries.fasta", [s for s in specimens if s.processid in selected])
    log = []

    def run(command: list[str]) -> str:
        completed = subprocess.run(command, cwd=work, check=True, capture_output=True, text=True, timeout=300)
        log.append({"command": command, "stdout": completed.stdout, "stderr": completed.stderr})
        return completed.stdout

    version = run([str(blast_dir / "blastn"), "-version"])
    expected_version = json.loads((package_dir / "manifest.json").read_text())["tools"]["blastn"]
    if version.strip() != expected_version:
        raise ValueError("BLAST version differs from frozen method")
    run([str(blast_dir / "makeblastdb"), "-in", "reference.fasta", "-dbtype", "nucl", "-parse_seqids", "-out", "reference"])
    run([str(blast_dir / "blastn"), "-task", "blastn", "-query", "queries.fasta", "-db", "reference",
         "-out", "alignments.tsv", "-outfmt", "6 " + BLAST_FIELDS, "-evalue", "0.000001", "-word_size", "11",
         "-reward", "2", "-penalty", "-3", "-gapopen", "5", "-gapextend", "2", "-dust", "no",
         "-soft_masking", "false", "-strand", "both", "-max_hsps", "1", "-max_target_seqs", str(len(refs)),
         "-num_threads", "1"])
    write_json(work / "commands.json", log)
    if (work / "alignments.tsv").read_bytes() != (package_dir / "alignments.tsv").read_bytes():
        raise ValueError("BLAST replay differs from original selected output")
    aligner = Align.PairwiseAligner(mode="local", match_score=2, mismatch_score=-3, open_gap_score=-7, extend_gap_score=-2)
    checks = []
    for row in json.loads((package_dir / "result.json").read_text())["queries"]:
        h = row["best_alignment"]
        if h["gaps"]:
            raise ValueError("Reviewed independent-score recipe requires gap-free top HSPs")
        query = by_id[row["specimen_id"]].sequence
        reference = by_id[h["reference_id"]].sequence
        qa = query[h["qstart"] - 1:h["qend"]]
        ra = reference[h["sstart"] - 1:h["send"]]
        if qa != h["query_alignment"] or ra != h["reference_alignment"]:
            raise ValueError("Independent forward interval reconstruction failed")
        identical = sum(a == b for a, b in zip(qa, ra, strict=True))
        if identical != h["identical"]:
            raise ValueError("Independent aligned symbol count failed")
        check = {"case_id": row["case_id"], "identical_columns": identical,
                 "nn_columns": sum(a == b == "N" for a, b in zip(qa, ra, strict=True))}
        if "N" in query or "N" in reference:
            checks.append({**check, "independent_score": "Not compared: literal-N pairwise scoring is not the BLAST ambiguity-scoring model."})
            continue
        score = aligner.score(query, reference)
        raw = 2 * h["identical"] - 3 * (h["alignment_length"] - h["identical"])
        if score != raw:
            raise ValueError("Biopython and recomputed BLAST raw scores disagree")
        checks.append({**check, "biopython_score": score, "blast_recomputed_raw_score": raw})
    write_json(work / "verification.json", {"blast_replay_bytes_equal": True,
               "alignments_sha256": sha256_file(work / "alignments.tsv"), "biopython_version": Bio.__version__,
               "method": "Reconstruct all top aligned strings and counts; local pairwise raw-score comparison only for N-free sequences.",
               "independent_top_scores": checks})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/science/barcode-v1"))
    parser.add_argument("--alignments", type=Path, default=Path("artifacts/science/caninv-v1/analysis/alignments.tsv"))
    parser.add_argument("--output", type=Path, required=True, help="New directory; never overwrites an existing edition")
    parser.add_argument("--replay-work", type=Path, help="Optional new directory for exact BLAST replay and independent Biopython scores")
    parser.add_argument("--blast-dir", type=Path, default=Path("artifacts/science/tools/ncbi-blast-2.17.0+/bin"))
    args = parser.parse_args()
    prepare_package(args.source, args.alignments, args.output)
    package = verify_package(args.output)
    if args.replay_work:
        replay(args.output, args.replay_work, args.blast_dir)
    print(json.dumps({"edition": package["edition"], "output": str(args.output),
                      "cases": [{key: c[key] for key in ("case_id", "specimen_id", "recommended_conclusion")}
                                for c in package["cases"]]}, indent=2))


if __name__ == "__main__":
    main()
