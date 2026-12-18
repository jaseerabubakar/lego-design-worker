"""LEGO Builder design worker: one run takes one job off the queue, makes the design, uploads it.

Job message (JSON):
  {"id": "<design id>", "idea": "a dog sitting down", "from": "<earlier design id>"?,
   "model": "claude-opus-5-5"?, "effort": "high"?}

Results go to the `designs` blob container under <id>/:
  status.json   always: state (running|ready|failed), costs, timings, problems
  build.ldr     the design, for the three.js viewer
  record.tar.gz the full Brickwright record, so a later job can change this design ("from")

Runs on Azure Container Apps Jobs, started by the queue. Auth is the job's managed identity.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import time
from datetime import UTC, datetime
from pathlib import Path

from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings
from azure.storage.queue import QueueClient

sys.path.insert(0, str(Path(__file__).parent))
import parts  # noqa: E402

ACCOUNT = os.environ["STORAGE_ACCOUNT"]
QUEUE = os.environ.get("QUEUE_NAME", "design-jobs")
CONTAINER = os.environ.get("BLOB_CONTAINER", "designs")
DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-opus-5-5")
MAX_COST = os.environ.get("MAX_COST_PER_RUN", "3")
ATTEMPTS = 3  # runs per job: the first try plus up to two retries or part fixes
RECORDS = Path("/tmp/records")
BRICKWRIGHT = "/opt/brickwright/.venv/bin/brickwright"

cred = DefaultAzureCredential()
blobs = BlobServiceClient(f"https://{ACCOUNT}.blob.core.windows.net", credential=cred).get_container_client(CONTAINER)
queue = QueueClient(f"https://{ACCOUNT}.queue.core.windows.net", QUEUE, credential=cred)


def put(name: str, data: bytes | str, kind: str) -> None:
    blobs.upload_blob(name, data, overwrite=True, content_settings=ContentSettings(content_type=kind))


def get_status(design_id: str) -> dict:
    try:
        return json.loads(blobs.download_blob(f"{design_id}/status.json").readall())
    except Exception:
        return {}


def set_status(design_id: str, status: dict, **changes) -> None:
    status.update(changes, updated=datetime.now(UTC).isoformat(timespec="seconds"))
    put(f"{design_id}/status.json", json.dumps(status, indent=1), "application/json")


def fetch_record(design_id: str) -> str:
    """Unpack an earlier design's Brickwright record into RECORDS and return its record id."""
    data = blobs.download_blob(f"{design_id}/record.tar.gz").readall()
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(RECORDS, filter="data")
    return get_status(design_id)["record_id"]


def run_brickwright(prompt: str, model: str, effort: str, from_record: str | None) -> Path | None:
    """Run one generation and return its record folder (None if it didn't make one)."""
    before = set(RECORDS.iterdir())
    cmd = [BRICKWRIGHT, "generate", prompt, "--model", model, "--effort", effort,
           "--records-dir", str(RECORDS), "--max-cost", MAX_COST]
    if from_record:
        cmd += ["--from", from_record]
    print("running:", " ".join(cmd[:2]), "model", model, "from", from_record, flush=True)
    subprocess.run(cmd, check=False, timeout=900)
    new = [p for p in RECORDS.iterdir() if p not in before and (p / "meta.json").exists()]
    if not new:
        return None
    rec = new[0]
    # The agent sometimes stops after a passing check without calling finalize. Validate and
    # finalize it here instead of paying for a whole new run.
    # Only when the agent actually checked a build of its own: a fork that crashed before doing
    # anything still holds the earlier design, and finalizing that would pass it off as the change.
    meta = json.loads((rec / "meta.json").read_text())
    changed = from_record is None or (rec / "build.py").read_bytes() != (RECORDS / from_record / "build.py").read_bytes()
    if (not meta.get("finalized") and meta.get("stop_reason") == "model_stopped"
            and meta.get("validations", 0) > 0 and (rec / "build.py").exists() and changed):
        print("agent stopped without finalizing: validating and finalizing", rec.name, flush=True)
        for step in ("validate", "finalize"):
            subprocess.run([BRICKWRIGHT, "external", step, rec.name, "--records-dir", str(RECORDS)],
                           check=False, timeout=300)
    return rec


def find(d, key):
    if isinstance(d, dict):
        if key in d:
            return d[key]
        for v in d.values():
            r = find(v, key)
            if r is not None:
                return r
    return None


def handle(job: dict) -> None:
    design_id, idea = job["id"], job["idea"]
    model, effort = job.get("model", DEFAULT_MODEL), job.get("effort", "high")
    status = get_status(design_id) or {"id": design_id, "idea": idea, "from": job.get("from"), "runs": []}
    set_status(design_id, status, state="running", started=datetime.now(UTC).isoformat(timespec="seconds"))

    base = fetch_record(job["from"]) if job.get("from") else None
    prompt = f"{idea}\n\n{parts.PROMPT}"
    if base:
        prompt = f"Change this build: {idea}\nKeep everything else the same.\n\n{parts.PROMPT}"

    for attempt in range(1, ATTEMPTS + 1):
        t0 = time.time()
        rec = run_brickwright(prompt, model, effort, base)
        meta = json.loads((rec / "meta.json").read_text()) if rec else {}
        ldr = rec / "out" / "build.ldr" if rec else None
        ok = bool(meta) and meta.get("status") == "valid" and meta.get("finalized") and ldr.exists()
        bad = parts.check_ldr(ldr) if ok else []
        status["runs"].append({
            "attempt": attempt, "record_id": rec.name if rec else None, "valid": ok, "blocked_parts": bad,
            "cost_usd": round(find(meta, "cost_usd") or 0, 4), "seconds": round(time.time() - t0),
            "stop_reason": meta.get("stop_reason"),
        })
        set_status(design_id, status)

        if ok and not bad:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as t:
                t.add(rec, arcname=rec.name)
            put(f"{design_id}/record.tar.gz", buf.getvalue(), "application/gzip")
            put(f"{design_id}/build.ldr", ldr.read_text(), "text/plain")
            pieces = sum(1 for l in ldr.read_text().splitlines() if l.startswith("1 ") and l.lower().endswith(".dat"))
            set_status(design_id, status, state="ready", record_id=rec.name, pieces=pieces,
                       cost_usd=round(sum(r["cost_usd"] for r in status["runs"]), 4))
            return

        if ok and bad:
            # A valid build with off-list parts: ask the agent to swap just those parts.
            base = rec.name
            prompt = ("Replace these parts, which children won't have, with common bricks, plates, tiles or "
                      "slopes, and keep the look the same: " + "; ".join(bad) + f"\n\n{parts.PROMPT}")
        # Otherwise (stalled or invalid) the next attempt retries from the same starting point.

    set_status(design_id, status, state="failed", cost_usd=round(sum(r["cost_usd"] for r in status["runs"]), 4))


def main() -> None:
    RECORDS.mkdir(parents=True, exist_ok=True)
    msgs = queue.receive_messages(max_messages=1, visibility_timeout=3600)
    msg = next(iter(msgs), None)
    if msg is None:
        print("no job waiting")
        return
    job = json.loads(msg.content)
    print("job", job.get("id"), "try", msg.dequeue_count, flush=True)
    if msg.dequeue_count > 2:
        # The job crashed twice already: give up rather than loop forever.
        set_status(job["id"], get_status(job["id"]) or {"id": job["id"]}, state="failed", error="worker crashed")
        queue.delete_message(msg)
        return
    try:
        handle(job)
    except Exception as e:
        set_status(job["id"], get_status(job["id"]) or {"id": job["id"]}, state="failed", error=repr(e)[:500])
        raise
    finally:
        queue.delete_message(msg)


if __name__ == "__main__":
    main()
