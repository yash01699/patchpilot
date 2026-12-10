import os
import json
import hmac
import hashlib

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from dotenv import load_dotenv

from app.github_client import get_failed_jobs
from app.investigator import investigate_failure
from app.slack_client import send_slack_message

load_dotenv()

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
        run_id = run["id"]
        run_url = run["html_url"]

        background_tasks.add_task(
            process_failure,
            repository,
            run_id,
            run_url
        )

        return {"message": "Failure received. Investigation started."}

    return {"message": "Event ignored"}


def process_failure(repository, run_id, run_url):

    jobs = get_failed_jobs(repository, run_id)

    report = investigate_failure(jobs)

    report["repository"] = repository
    report["run_url"] = run_url

    send_slack_message(report)