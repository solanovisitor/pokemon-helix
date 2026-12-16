"""Plan/claim/reconcile bounded persistent generation batches; no automatic inference."""
from __future__ import annotations
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventures import AdventureStore
from genetics.batches import BatchQueue, job_id
from genetics.primers import canonical, digest


def flux_plan(queue: BatchQueue, identity: str, script: Path, prompt_file: Path, output: Path,
              model: str, model_id: str, lora_id: str) -> dict:
    """Prepare a single founder request; retain code/model/LoRA and unique prompt.

    The supplied provider exposes one --image, not two parent references. Child
    requests are refused until a provider supports both references or an explicit
    separately reviewed parent-reference-sheet workflow has been implemented.
    """
    if queue.max_workers > 5:
        raise ValueError("the supplied Flux provider supports a queue bound of at most five parallel requests")
    if not all(isinstance(value, str) and 1 <= len(value) <= 200 for value in (model, model_id, lora_id)):
        raise ValueError("explicit provider profile, model identifier and LoRA identifier (or 'none') required")
    row = queue.db.execute("SELECT * FROM jobs WHERE id=?", (identity,)).fetchone()
    if row is None or row["stage"] != "source-art":
        raise ValueError("flux plans require a reserved source-art job")
    payload = json.loads(row["payload"])
    store = AdventureStore.open(payload["adventure_path"])
    try:
        person = store.individual(row["owner_id"])
        if person["parents"]:
            raise ValueError("single-image Flux adapter cannot preserve both actual parent references; no child invocation authorized")
        if store.accepted(person["id"], "source-art") is not None:
            raise ValueError("accepted source artwork already exists; do not schedule a replacement request")
        profile = store.accepted(person["id"], "profile")
        if profile is None:
            raise ValueError("accept this individual's genome-conditioned profile first")
        raw = script.read_bytes(); tree = ast.parse(raw)
        flags = {arg.value for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"
                 for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)}
        if not {"--prompt", "--out", "--model"} <= flags:
            raise ValueError("provider CLI no longer has the reviewed single-request interface")
        prompt = prompt_file.read_text()
        if not 20 <= len(prompt) <= 32000 or person["id"] not in prompt or person["genome_sha256"] not in prompt:
            raise ValueError("individual prompt must bind its full identity and canonical genome checksum")
        if output.exists():
            raise ValueError("choose a new explicit output path; accepted artwork cannot be overwritten")
        return {"schema_version": 1, "mode": "plan_only", "job_id": identity,
                "argv": [sys.executable, str(script.resolve()), "--model", model, "--prompt", prompt, "--out", str(output.resolve())],
                "provenance": {"provider": "user_supplied_flux_cli", "script_sha256": sha256(raw).hexdigest(),
                               "model": model_id, "provider_profile": model, "lora": lora_id,
                               "prompt_sha256": sha256(prompt.encode()).hexdigest(), "profile_sha256": profile["sha256"],
                               "context_sha256": digest(store.generation_context(person["id"]))},
                "maximum_parallel_provider_jobs": 5,
                "limitation": "No actual request made. One unique founder prompt/output per job; offspring needs both parent images."}
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--max-workers", type=int, default=4)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan"); plan.add_argument("--adventure", type=Path, action="append", required=True)
    status = sub.add_parser("status"); status.add_argument("--after"); status.add_argument("--limit", type=int, default=100)
    status.add_argument("--status")
    claim = sub.add_parser("claim"); claim.add_argument("--worker", required=True); claim.add_argument("--stage")
    claim.add_argument("--lease-seconds", type=int, default=900)
    for name in ("begin", "heartbeat", "complete", "review"):
        p = sub.add_parser(name); p.add_argument("--job", required=True); p.add_argument("--token", required=True)
        if name == "begin": p.add_argument("--request-sha256", required=True)
        elif name == "heartbeat": p.add_argument("--lease-seconds", type=int, default=900)
        elif name == "complete": p.add_argument("--result-sha256", required=True)
        else:
            p.add_argument("--art-dir", type=Path, required=True); p.add_argument("--note", required=True)
    p = sub.add_parser("reconcile"); p.add_argument("--job", required=True)
    p.add_argument("--outcome", choices=("accepted", "no_result", "failed"), required=True)
    p.add_argument("--note", required=True); p.add_argument("--result-sha256")
    p = sub.add_parser("flux-plan"); p.add_argument("--job", required=True)
    p.add_argument("--script", type=Path, required=True); p.add_argument("--prompt-file", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True); p.add_argument("--model", required=True)
    p.add_argument("--model-id", required=True); p.add_argument("--lora-id", required=True)
    args = parser.parse_args()
    queue = BatchQueue(args.queue, max_workers=args.max_workers)
    try:
        if args.command == "plan": result = [queue.plan(path) for path in args.adventure]
        elif args.command == "status": result = queue.summary() | queue.page(after=args.after, limit=args.limit, status=args.status)
        elif args.command == "claim": result = queue.claim(args.worker, stage=args.stage, lease_seconds=args.lease_seconds)
        elif args.command == "begin": result = queue.begin_external(args.job, args.token, args.request_sha256)
        elif args.command == "heartbeat": result = queue.heartbeat(args.job, args.token, lease_seconds=args.lease_seconds)
        elif args.command == "complete": result = queue.complete(args.job, args.token, args.result_sha256)
        elif args.command == "review": result = queue.finish_review(args.job, args.token, args.art_dir, args.note)
        elif args.command == "reconcile": result = queue.reconcile(args.job, outcome=args.outcome, note=args.note, result_sha256=args.result_sha256)
        else: result = flux_plan(queue, args.job, args.script, args.prompt_file, args.out, args.model, args.model_id, args.lora_id)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    finally:
        queue.close()


if __name__ == "__main__":
    try: main()
    except (ValueError, OSError, KeyError) as error: raise SystemExit(str(error)) from error
