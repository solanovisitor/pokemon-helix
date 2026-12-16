"""Prepare locally, or explicitly send ONE paid OpenRouter image request.

No retries, fallback models, redirects, ROM edits or save access. Every invocation
requires a new output directory. Review provenance.json before any further call.
API: https://openrouter.ai/docs/guides/overview/multimodal/image-generation
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ENDPOINT = "https://openrouter.ai/api/v1/images"
DOCS = "https://openrouter.ai/docs/guides/overview/multimodal/image-generation"
TIMEOUT = 240
MAX_RESPONSE = 64 * 1024 * 1024
MODEL_PATTERN = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.:/-]+"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
spec = importlib.util.spec_from_file_location("selected_openrouter_key", Path(__file__).with_name("play-live-from-env.py"))
selected_key = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selected_key)


class GenerationError(ValueError):
    """Fixed messages only; upstream bodies and credentials must not be logged."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def now():
    return datetime.now(timezone.utc).isoformat()


def png_size(raw):
    if len(raw) < 33 or not raw.startswith(PNG_SIGNATURE) or raw[8:16] != b"\0\0\0\rIHDR":
        raise GenerationError("Expected PNG bytes with a valid IHDR header.")
    width, height = struct.unpack(">2I", raw[16:24])
    if not 1 <= width <= 16384 or not 1 <= height <= 16384:
        raise GenerationError("PNG dimensions exceed the bounded image input/output.")
    return [width, height]


def write_report(folder, report):
    temporary = folder / ".provenance.tmp"
    temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    temporary.replace(folder / "provenance.json")


def prepare(args):
    if len(args.model) > 160 or not re.fullmatch(MODEL_PATTERN, args.model):
        raise GenerationError("Specify one explicit provider/model identifier.")
    if getattr(args, "stream", False) and args.reference:
        raise GenerationError("OpenRouter currently rejects streaming requests with image references.")
    prompt_bytes = args.prompt.read_bytes()
    prompt = prompt_bytes.decode("utf-8")
    if not prompt.strip() or len(prompt) > 20000:
        raise GenerationError("Prompt must contain 1 to 20000 characters.")
    if len(args.reference) > 8:
        raise GenerationError("At most eight local PNG references are supported.")
    body = {"model": args.model, "prompt": prompt, "n": 1, "aspect_ratio": "3:2",
            "quality": "high", "output_format": "png", "provider": {"allow_fallbacks": False}}
    if getattr(args, "stream", False):
        body["stream"] = True
    references, copies, inputs = [], {"prompt.txt": prompt_bytes}, []
    for number, path in enumerate(args.reference, 1):
        if path.stat().st_size > 20 * 1024 * 1024:
            raise GenerationError("Reference PNG exceeds 20 MiB.")
        raw = path.read_bytes()
        size = png_size(raw)
        name = f"reference-{number:02d}.png"
        copies[name] = raw
        references.append({"source_path": str(path.resolve()), "retained_path": name,
                           "sha256": sha256(raw).hexdigest(), "bytes": len(raw), "dimensions": size})
        inputs.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(raw).decode("ascii")}})
    if inputs:
        body["input_references"] = inputs
    request_bytes = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(request_bytes) > MAX_RESPONSE:
        raise GenerationError("Combined request exceeds 64 MiB.")
    report = {"schema_version": 1, "status": "prepared", "prepared_at_utc": now(),
              "endpoint": ENDPOINT, "api_documentation": DOCS, "model_requested": args.model,
              "model_returned": None, "request_count": 0, "timeout_seconds": TIMEOUT,
              "prompt": prompt, "prompt_sha256": sha256(prompt_bytes).hexdigest(),
              "prompt_path": "prompt.txt", "references": references,
              "parameters": {k: v for k, v in body.items() if k not in {"prompt", "input_references", "model"}},
              "request_body_sha256": sha256(request_bytes).hexdigest(),
              "automatic_retries": False, "redirects": False, "model_fallbacks": False,
              "visual_acceptance": "not reviewed; generation never installs game assets"}
    folder = args.output_dir.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    for name, raw in copies.items():
        (folder / name).write_bytes(raw)
    write_report(folder, report)
    return folder, request_bytes, report


def read_stream(response, folder, report, key):
    """Retain only a completed image; partial frames never become accepted art."""
    total = 0
    partials = 0
    for raw_line in response:
        total += len(raw_line)
        if total > MAX_RESPONSE:
            raise GenerationError("Stream exceeded 64 MiB.")
        if not raw_line.startswith(b"data:"):
            continue
        payload = raw_line[5:].strip()
        if payload == b"[DONE]":
            break
        event = json.loads(payload)
        if event.get("type") == "image_generation.partial_image":
            partials += 1
            report["partial_images_received"] = partials
            write_report(folder, report)
        elif event.get("type") == "image_generation.completed":
            return {"data": [{"b64_json": event["b64_json"],
                              "media_type": event.get("media_type", "image/png")}],
                    "usage": event.get("usage"), "model": event.get("model")}
        elif event.get("type") == "error":
            error = event.get("error", {})
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,60}", code) and key not in code:
                report["provider_error_code"] = code
            raise GenerationError("Provider returned a stream error.")
    raise GenerationError("Stream ended without a completed image.")


def generate(args, environment=None):
    folder, request_bytes, report = prepare(args)
    if not args.live:
        return report
    try:
        if args.env_file is not None:
            key = selected_key.read_openrouter_key(args.env_file)
        else:
            env = os.environ if environment is None else environment
            key = env.get("OPENROUTER_API_KEY", "")
            if not key or len(key) > 4096 or any(not 33 <= ord(c) <= 126 for c in key):
                raise selected_key.KeyFileError("Set OPENROUTER_API_KEY or select --env-file.")
    except selected_key.KeyFileError:
        report.update(status="not_attempted", error="credential_unavailable_or_invalid")
        write_report(folder, report)
        raise GenerationError("A valid selected OPENROUTER_API_KEY is required; no request was sent.") from None
    request = Request(ENDPOINT, data=request_bytes, method="POST",
                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"})
    opener = build_opener(NoRedirect())
    # Durable before the network boundary: interrupted attempts cannot look dry.
    report.update(status="attempted", attempted_at_utc=now(), request_count=1,
                  completion="unknown_until_response", billing="unknown_until_response")
    write_report(folder, report)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            report["http_status"] = response.status
            generation_id = response.headers.get("X-Generation-Id", "")
            if re.fullmatch(r"gen-[A-Za-z0-9_-]{1,100}", generation_id) and key not in generation_id:
                report["generation_id"] = generation_id
            write_report(folder, report)
            if getattr(args, "stream", False):
                result = read_stream(response, folder, report, key)
            else:
                raw = response.read(MAX_RESPONSE + 1)
                report["response_sha256"] = sha256(raw).hexdigest()
                if len(raw) > MAX_RESPONSE:
                    raise GenerationError("Response exceeded 64 MiB.")
                result = json.loads(raw)
        if not isinstance(result, dict):
            raise GenerationError("Expected an image response object.")
        # Keep numeric accounting, never arbitrary strings echoed by a service.
        usage = result.get("usage")
        if isinstance(usage, dict):
            report["usage"] = {k: v for k, v in usage.items() if k in {"prompt_tokens", "completion_tokens", "total_tokens", "cost"}
                               and type(v) in {int, float} and math.isfinite(v) and v >= 0}
        model = result.get("model")
        if isinstance(model, str) and len(model) <= 160 and re.fullmatch(MODEL_PATTERN, model) and key not in model:
            report["model_returned"] = model
        data = result.get("data")
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise GenerationError("Expected exactly one returned image.")
        if data[0].get("media_type", "image/png") != "image/png":
            raise GenerationError("Provider did not return requested PNG format.")
        image = base64.b64decode(data[0]["b64_json"], validate=True)
        dimensions = png_size(image)
        (folder / "image.png").write_bytes(image)
        report.update(status="completed", completion="image_received", billing="see_usage_or_provider_account",
                      source_sha256=sha256(image).hexdigest(),
                      output={"path": "image.png", "sha256": sha256(image).hexdigest(), "bytes": len(image),
                              "media_type": "image/png", "dimensions": dimensions})
    except HTTPError as error:
        report.update(status="failed_response", http_status=error.code, error="http_error",
                      completion="no_image_received", billing="check_provider_account")
        try:
            diagnostic = json.loads(error.read(4096)).get("error", {})
            if isinstance(diagnostic, dict):
                for name in ("code", "message"):
                    value = diagnostic.get(name)
                    if isinstance(value, (str, int)):
                        if name == "code" and key in str(value):
                            continue
                        value = str(value).replace(key, "[REDACTED]")
                        value = re.sub(r"data:[^\s]+", "[REDACTED_IMAGE]", value)
                        report["provider_error_" + name] = value[:600]
        except (ValueError, OSError, AttributeError):
            pass
    except (TimeoutError, URLError, OSError) as error:
        report.update(status="unknown", error="transport_or_local_io_failure",
                      error_type=type(error).__name__,
                      completion="unknown; do not automatically retry", billing="check_provider_account")
    except (ValueError, KeyError, TypeError):
        report.update(status="invalid_response", error="response_validation_failed",
                      completion="unverified; do not automatically retry", billing="check_provider_account")
    except KeyboardInterrupt:
        report.update(status="unknown", error="interrupted", completion="unknown; do not automatically retry",
                      billing="check_provider_account")
    finally:
        report["finished_at_utc"] = now()
        write_report(folder, report)
    if report["status"] != "completed":
        raise GenerationError("Image request did not complete; inspect provenance.json before any further paid call.")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Send exactly one paid image request")
    mode.add_argument("--dry-run", action="store_true", help="Prepare locally without reading credentials (default)")
    parser.add_argument("--env-file", type=Path, help="Read only OPENROUTER_API_KEY; otherwise use process environment")
    parser.add_argument("--model", default="openai/gpt-image-2")
    parser.add_argument("--stream", action="store_true", help="Receive the documented SSE response for long-running generation")
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--reference", type=Path, action="append", default=[])
    parser.add_argument("--output-dir", type=Path, required=True, help="Must not exist, including for dry-run")
    args = parser.parse_args(argv)
    try:
        report = generate(args)
    except (GenerationError, OSError, UnicodeError):
        print("Generation/preparation stopped. Use a new output directory, valid local inputs and selected credentials; inspect provenance.json if created. No automatic retry occurred.", file=sys.stderr)
        return 1
    print(json.dumps({"status": report["status"], "model_requested": report["model_requested"],
                      "request_count": report["request_count"], "provenance": str(args.output_dir / "provenance.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
