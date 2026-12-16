# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "msprime==1.4.4", "tskit==1.0.3", "numpy==2.5.3",
#   "scipy==1.18.1", "biopython==1.88",
# ]
# ///
"""Synthetic-only, isolated library comparisons; never reads game saves/canon.

uv run --script scripts/benchmark-helix-dna.py --output NEW.json
All runtime imports happen in fresh workers. Timing samples include computation
only; import, whole-process wall time, peak RSS and artifact growth are separate.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SEED = 20260921
BINDINGS = {"request_id": "synthetic-1", "save_lineage": "fixture-branch",
            "individual_id": "companion-a", "snapshot_sha256": "a1" * 32,
            "quest_revision": 7}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def measure(label, function, repetitions=50, units=1):
    function()  # explicitly warmed, not represented as first-use time
    values = []
    for _ in range(repetitions):
        start = time.perf_counter_ns()
        function()
        values.append(time.perf_counter_ns() - start)
    median = statistics.median(values)
    return {"label": label, "repetitions": repetitions, "units_per_call": units,
            "raw_ns": values, "median_ns": median,
            "p95_ns": sorted(values)[math.ceil(.95 * repetitions) - 1],
            "units_per_second": units * 1e9 / median}


def wilson(successes, total):
    z = 1.959963984540054
    p = successes / total
    center = (p + z*z / (2*total)) / (1 + z*z/total)
    half = z * math.sqrt(p*(1-p)/total + z*z/(4*total*total)) / (1+z*z/total)
    return {"events": successes, "opportunities": total, "rate": p,
            "wilson_95": [center-half, center+half]}


def worker(kind):
    start = time.perf_counter_ns()
    result = {"kind": kind, "seed": SEED, "timings": []}
    if kind == "stdlib":
        from genetics.lab_simulation import canonical, indicator_signal, simulate
        from genetics.universal import Genome, Individual, InheritancePolicy, inherit
        result["import_ns"] = time.perf_counter_ns() - start
        scenarios = [simulate(c, "stable", BINDINGS) for c in ("sheltered", "exposed")]
        result["assay_vectors"] = scenarios
        lookup = {"sheltered": (11, 3), "exposed": (50, 8)}
        result["timings"].append(measure("no_simulation_authored_lookup", lambda: lookup["sheltered"], 1000))
        result["timings"].append(measure("pure_integer_signal_1001", lambda: [indicator_signal(x) for x in range(1001)], 100, 1001))
        result["timings"].append(measure("full_assay_with_hashes", lambda: simulate("exposed", "stable", BINDINGS), 1000))
        parents = [Individual(c*64, Genome(((i,)*96, (i+1,)*96)),
                              "synthetic_fixture", '{"fixture":"synthetic-only"}')
                   for c, i in (("a", 0), ("b", 2))]
        def mate(i):
            return inherit(*parents, namespace="42"*32, intent=f"benchmark-{i}",
                           seed="91"*32, policy=InheritancePolicy(mutation_ppm=0))
        result["timings"].append(measure("v3_two_gametes_96_loci", lambda: mate(0), 100))
        switches = opportunities = 0
        children = []
        audits = []
        for i in range(512):
            child, audit = mate(i)
            children.append(child.to_dict())
            audits.append(audit)
            for hap in audit["parental_homologs"]:
                for group in range(8):
                    block = hap[group*12:group*12+12]
                    switches += sum(a != b for a, b in zip(block, block[1:]))
                    opportunities += 11
        result["v3_linkage"] = wilson(switches, opportunities) | {"expected_rate": .12,
            "children":512,"zero_mutations":all(a["mutations"] == [] for a in audits),
            "replay_exact":mate(0)[0].to_dict() == children[0] and mate(0)[1] == audits[0],
            "output_sha256":hashlib.sha256(encoded([children,audits])).hexdigest()}
        result["serialized_growth_bytes"] = {str(n):len(encoded([children[:n],audits[:n]])) for n in (1,32,512)}
        result["assay_json_bytes"] = [len(canonical(x)) for x in scenarios]
        result["max_binding_result_bytes"] = len(canonical(simulate("sheltered", "sensitive", BINDINGS |
            {k:"x"*64 for k in ("request_id","save_lineage","individual_id")} | {"quest_revision":65535})))
    elif kind == "scipy":
        import numpy as np
        from scipy.integrate import solve_ivp
        result["import_ns"] = time.perf_counter_ns() - start
        stimuli = [0,50,100,450,500,550]
        targets = np.asarray([10+80*s*s/(250000+s*s) for s in stimuli])
        def integrate():
            return solve_ivp(lambda t,y: targets-y, (0,30), np.full(6,10.),
                             method="DOP853", rtol=1e-10, atol=1e-12, t_eval=[30])
        ode = integrate()
        result["timings"].append(measure("six_reporter_odes_to_t30", integrate, 50, 6))
        result["analytic_equilibrium"] = targets.tolist()
        result["ode_endpoint"] = ode.y[:,-1].tolist()
        result["max_abs_equilibrium_error"] = float(max(abs(ode.y[:,-1]-targets)))
        result["ode_success"] = bool(ode.success)
        result["function_evaluations"] = ode.nfev
        result["rounded_outputs"] = np.floor(ode.y[:,-1]+.5).astype(int).tolist()
        x = np.arange(1001,dtype=np.int64)
        def batch(): return 10+(80*x*x+(250000+x*x)//2)//(250000+x*x)
        result["timings"].append(measure("numpy_integer_signal_1001", batch, 100, 1001))
        result["batch_digest"] = hashlib.sha256(encoded(batch().tolist())).hexdigest()
        # Separate sensitivity experiment; these parameters NEVER enter runtime.
        result["sensitivity"] = []
        for k in (400,500,600):
            for h in (1,2,4):
                f = lambda s:10+80*s**h/(k**h+s**h)
                spans = [f(base+50)-f(base-50) for base in (50,500)]
                result["sensitivity"].append({"k":k,"h":h,"unrounded_spans":spans,
                                              "exposed_more_sensitive":spans[1]>spans[0]})
        result["serialized_trace_bytes"] = {str(n):len(encoded(solve_ivp(lambda t,y:targets-y,
            (0,30),np.full(6,10.),rtol=1e-10,atol=1e-12,t_eval=np.linspace(0,30,n)).y.tolist()))
            for n in (2,32,1001)}
    elif kind == "msprime":
        import msprime
        import tskit
        result["import_ns"] = time.perf_counter_ns() - start
        pb=msprime.PedigreeBuilder()
        a,b=pb.add_individual(time=1),pb.add_individual(time=1)
        pb.add_individual(time=0,parents=[a,b],is_sample=True)
        pedigree=pb.finalise(sequence_length=12)
        # msprime's discrete DTWF/fixed-pedigree implementation advances beyond
        # each integer breakpoint: P(switch)=1-exp(-r), not continuous Haldane.
        # benchmark-v1 retains the rejected continuous-map diagnostic.
        rate=-math.log(1-.12)
        def trio(seed=SEED, r=rate):
            return msprime.sim_ancestry(initial_state=pedigree,model="fixed_pedigree",
                                       recombination_rate=r,random_seed=seed)
        result["timings"].append(measure("fixed_pedigree_two_gametes_12_loci", trio, 100))
        paths=[]
        switches=opportunities=0
        for i in range(512):
            ts=trio(SEED+i)
            pair=[[ts.at(pos).parent(int(sample)) for pos in range(12)] for sample in ts.samples()]
            assert set(pair[0]) <= {0,1} and set(pair[1]) <= {2,3}
            paths.append(pair)
            switches += sum(a!=b for hap in pair for a,b in zip(hap,hap[1:]))
            opportunities += 22
        zero=trio(r=0)
        result["linkage"] = wilson(switches,opportunities) | {"expected_rate":.12,
            "crossover_poisson_rate":rate,"replicates":512,
            "mapping":"discrete p=1-exp(-rate); not continuous Haldane",
            "parental_ownership":True,"zero_recombination_one_tree":zero.num_trees==1,
            "same_seed_equal_ignoring_provenance":trio().equals(trio(),ignore_provenance=True),
            "path_sha256":hashlib.sha256(encoded(paths)).hexdigest()}
        result["growth"] = []
        for n in (2,32,256):
            def ancestry():
                return msprime.sim_ancestry(n,population_size=1000,sequence_length=96000,
                                           recombination_rate=1e-8,random_seed=SEED)
            ts=ancestry()
            with tempfile.NamedTemporaryFile(suffix=".trees") as file:
                ts.dump(file.name)
                dump_bytes=os.path.getsize(file.name)
                assert tskit.load(file.name).equals(ts)
            result["timings"].append(measure(f"coalescent_{n}_diploids_96kb",ancestry,10,n))
            result["growth"].append({"diploids":n,"nodes":ts.num_nodes,"edges":ts.num_edges,
                "trees":ts.num_trees,"table_bytes":ts.nbytes,"dump_bytes":dump_bytes})
        result["trio_serialized_paths_bytes"] = {str(n):len(encoded(paths[:n])) for n in (1,32,512)}
    elif kind == "biopython":
        from Bio import SeqIO
        from Bio.Seq import Seq
        result["import_ns"] = time.perf_counter_ns() - start
        sequence="ACGT"*24
        rows=[]
        for n in (1,32,512):
            fasta="".join(f">synthetic-{i}\n{sequence}\n" for i in range(n))
            def parse(): return list(SeqIO.parse(io.StringIO(fasta),"fasta"))
            records=parse()
            assert all(str(r.seq)==sequence for r in records)
            result["timings"].append(measure(f"parse_{n}_96base_fasta",parse,50,n))
            rows.append({"records":n,"input_bytes":len(fasta.encode()),
                         "reverse_complement":str(Seq(sequence).reverse_complement())})
        result["growth"] = rows
        result["limitation"] = "Sequence IO and transforms; no inheritance or expression inference."
    else:
        raise ValueError(kind)
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["peak_rss_bytes"] = int(rss if sys.platform=="darwin" else rss*1024)
    result["worker_total_ns"] = time.perf_counter_ns()-start
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--worker",choices=("stdlib","scipy","msprime","biopython"))
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker),sort_keys=True))
        return
    if args.output is None or args.output.exists():
        parser.error("--output must name a new file")
    report={"schema":"helix-dna-benchmark-v1","synthetic_only":True,
            "date_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
            "machine":{"platform":platform.platform(),"machine":platform.machine(),
                       "python":sys.version,"cpu_count":os.cpu_count()},
            "versions":{p:importlib.metadata.version(p) for p in ("msprime","tskit","numpy","scipy","biopython")},
            "source_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (Path(__file__),ROOT/"genetics/lab_simulation.py",ROOT/"genetics/universal.py")},
            "method":"fresh subprocess per backend; warm calls timed separately; RSS whole process; no emulator/GBA measurements",
            "workers":[]}
    for kind in ("stdlib","scipy","msprime","biopython"):
        start=time.perf_counter_ns()
        process=subprocess.run([sys.executable,str(Path(__file__).resolve()),"--worker",kind],
                               cwd=ROOT,text=True,capture_output=True,check=True,timeout=60)
        value=json.loads(process.stdout)
        value["parent_observed_process_ns"]=time.perf_counter_ns()-start
        value["stderr"]=process.stderr
        report["workers"].append(value)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x") as file:
        json.dump(report,file,indent=2,sort_keys=True)
        file.write("\n")
    print(json.dumps({"output":str(args.output),"sha256":hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "worker_rss":{w["kind"]:w["peak_rss_bytes"] for w in report["workers"]}}))


if __name__=="__main__":
    main()
