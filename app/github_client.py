import os

import requests

API = "https://api.github.com"


def _headers() -> dict[str, str]:
    # Read at call time: main.py calls load_dotenv() after this module is imported.
    return {
        "Authorization": f"Bearer {os.getenv('GITHUB_TOKEN')}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def get_failed_jobs(repository, run_id):
    response = requests.get(
        f"{API}/repos/{repository}/actions/runs/{run_id}/jobs",
        headers=_headers(),
        timeout=30,
    )
    response.raise_for_status()

    failed_jobs = []
    for job in response.json().get("jobs", []):
        if job["conclusion"] == "failure":
            failed_jobs.append({
                "job_name": job["name"],
                "job_id": job["id"],
                "failed_steps": [
                    step["name"]
                    for step in job.get("steps", [])
                    if step.get("conclusion") == "failure"
                ],
            })
    return failed_jobs


def get_job_logs(repository, job_id) -> str:
    """Plain-text log for one job. GitHub answers with a redirect to a signed URL."""
    response = requests.get(
        f"{API}/repos/{repository}/actions/jobs/{job_id}/logs",
        headers=_headers(),
        timeout=60,
    )
    response.raise_for_status()
    return response.text


def get_repo(repository) -> dict:
    response = requests.get(f"{API}/repos/{repository}", headers=_headers(), timeout=30)
    response.raise_for_status()
    return response.json()


def create_pull_request(repository, head, base, title, body) -> str:
    """Open a draft PR and return its URL. Draft so a human reviews before merge."""
    response = requests.post(
        f"{API}/repos/{repository}/pulls",
        headers=_headers(),
        json={"title": title, "head": head, "base": base, "body": body, "draft": True},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["html_url"]
