"""Render or serve the offline DNA lab. No external service or save-file access."""
from __future__ import annotations

import argparse
import base64
from dataclasses import replace
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.expression import ExpressionProfile
from genetics.lab import LabConfig, edit_preview, hypothetical_edit, inheritance_probabilities, life_history, simulate
from genetics.models import Genotype, Individual, Mutation


def read_individual(value):
    genotype = Genotype.from_dict(value["genotype"])
    if value["genome_sha256"] != hashlib.sha256(genotype.pack()).hexdigest() or value["alleles"] != [list(h) for h in genotype.haplotypes]:
        raise ValueError("Saved individual genome differs from its identity")
    return Individual(value["id"], value["species_id"], value["generation"], genotype,
                      tuple(value["parents"]) if value["parents"] else None,
                      tuple(Mutation(**mutation) for mutation in value["mutations"]))


def library():
    source = ROOT / "assets/identity/lineage/working-experiment.json"
    experiment = json.loads(source.read_text())
    manifest = json.loads((ROOT / "assets/identity/lineage/manifest.json").read_text())
    individuals = {value["id"]: value for value in experiment["individuals"]}
    native = {identifier: read_individual(value) for identifier, value in individuals.items()}
    records = []
    for render in manifest["renders"]:
        key = "game_candidate_image" if render.get("game_candidate_image") else "source_image"
        raw = (ROOT / render[key]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != render[key + "_sha256"]:
            raise ValueError("A registered portrait changed")
        value = individuals[render["individual_id"]]
        profile = ExpressionProfile.model_validate_json((ROOT / render["expression_profile_file"]).read_text())
        if profile.individual_id != value["id"] or profile.provenance.genome_sha256 != value["genome_sha256"]:
            raise ValueError("Expression profile does not match this individual")
        records.append({"individual": value, "role": render["role"], "profile": profile.model_dump(mode="json"),
                        "image": "data:image/png;base64," + base64.b64encode(raw).decode(),
                        "art_sha256": render[key + "_sha256"]})
    edits = {}
    for index, record in enumerate(records):
        first = native[record["individual"]["id"]]
        second = native[records[index ^ 1]["individual"]["id"]]
        options = []
        for copy in range(2):
            for locus in range(32):
                for allele in range(4):
                    edited, audit = hypothetical_edit(first, copy=copy, locus=locus, allele=allele)
                    options.append({"packed_hex": edited.genotype.pack().hex(), "id": edited.id,
                                    "before": inheritance_probabilities(first.genotype, second.genotype, locus=locus, allele=allele),
                                    "after": inheritance_probabilities(edited.genotype, second.genotype, locus=locus, allele=allele),
                                    "changed": audit["changed"]})
        edits[first.id] = options
    return {"records": records, "individuals": list(individuals.values()), "edit_options": edits,
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}, native


def build_payload():
    data, native = library()
    default = LabConfig()
    data["experiments"] = [{"label": "48 individuals, steady habitat", "report": simulate(default)},
                           {"label": "Bottleneck: 6 individuals for 4 generations", "report": simulate(replace(default, bottleneck_generation=12, bottleneck_size=6, bottleneck_duration=4))},
                           {"label": "A different seed, same habitat", "report": simulate(replace(default, seed=20260921))}]
    data["default_config"] = default.__dict__
    data["life_history"] = {str(m): [life_history(age_days=day, training_xp=125, maturation_days=m) for day in range(85)] for m in (21, 28, 42)}
    data["training_thresholds"] = [0] + [level**3 for level in range(2, 101)]
    return data, native


def render(payload):
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    return (ROOT / "scripts/dna-lab.html").read_text().replace("/*__DATA__*/", data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/genetics/dna-lab.html")
    parser.add_argument("--serve", action="store_true", help="Enable custom experiments on loopback only")
    parser.add_argument("--port", type=int, default=8788)
    args = parser.parse_args()
    payload, native = build_payload()
    html = render(payload)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html)
    print(args.output.resolve(), flush=True)
    if not args.serve:
        return
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/":
                self.reply(404, b"Not found", "text/plain")
                return
            self.reply(200, html.encode(), "text/html; charset=utf-8")

        def do_POST(self):
            # No filesystem reads chosen by clients; no side effects. Reject
            # cross-origin forms and bound both request size and simulation cost.
            host = f"127.0.0.1:{args.port}"
            if (self.headers.get("Host") != host or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
                    or self.headers.get("Content-Type") != "application/json"):
                self.reply(403, b'{"error":"Same-origin JSON requests required"}', "application/json")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 4096:
                    raise ValueError("Request must contain 1..4096 bytes")
                value = json.loads(self.rfile.read(length))
                if self.path == "/api/simulate":
                    result = simulate(LabConfig.from_dict(value))
                elif self.path == "/api/edit":
                    if not isinstance(value, dict) or set(value) != {"first", "second", "copy", "locus", "allele", "seed", "scope"}:
                        raise ValueError("Invalid edit fields")
                    first, second = native[value.pop("first")], native[value.pop("second")]
                    result = edit_preview(first, second, **value)
                else:
                    self.reply(404, b'{"error":"Not found"}', "application/json")
                    return
                self.reply(200, json.dumps(result, separators=(",", ":")).encode(), "application/json")
            except (ValueError, TypeError, KeyError) as error:
                self.reply(400, json.dumps({"error": str(error)}).encode(), "application/json")
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"DNA lab: http://127.0.0.1:{args.port} (offline, stop with Ctrl-C)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
