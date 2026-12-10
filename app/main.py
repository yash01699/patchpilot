import os
import json
import hmac
import hashlib
import logging

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from dotenv import load_dotenv

from app import pipeline
from app.github_client import get_failed_jobs
from app.slack_client import send_slack_message

load_dotenv()

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("patchpilot")

app = FastAPI(title="PatchPilot")

WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET")


def verify_signature(payload: bytes, signature: str):
    expected = "sha256=" + hmac.new(
        WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


@app.get("/")
def health_check():
    return {"status": "PatchPilot is running"}


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks
):
    payload = await request.body()

    signature = request.headers.get("X-Hub-Signature-256", "")

    if not WEBHOOK_SECRET or not verify_signature(payload, signature):
        raise HTTPException(status_code=401, detail="Invalid signature")

    event = request.headers.get("X-GitHub-Event")
    data = json.loads(payload)

    # Only investigate completed, failed workflow runs
    if (
        event == "workflow_run"
        and data.get("action") == "completed"
        and data.get("workflow_run", {}).get("conclusion") == "failure"
    ):
        run = data["workflow_run"]
        repository = data["repository"]["full_name"]

        background_tasks.add_task(process_failure, repository, run)

        return {"message": "Failure received. Investigation started."}

    return {"message": "Event ignored"}


def process_failure(repository, run):
    """Background task. Always tries to send a Slack report, even if the fix pipeline crashes."""
    try:
        jobs = get_failed_jobs(repository, run["id"])
        report = pipeline.process(repository, run, jobs)
    except Exception as exc:
        log.exception("PatchPilot failed on %s run %s", repository, run.get("id"))
        report = {
            "repository": repository,
            "run_url": run.get("html_url", ""),
            "status": "ERROR",
            "findings": [],
            "pr_url": None,
            "pr_skipped": f"PatchPilot hit an error: {type(exc).__name__}: {exc}",
        }

    if report is not None:
        send_slack_message(report)