import os
import requests

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")


def get_failed_jobs(repository, run_id):

    url = (
        f"https://api.github.com/repos/{repository}"
        f"/actions/runs/{run_id}/jobs"
    )

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }

    response = requests.get(url, headers=headers, timeout=30)

    response.raise_for_status()

    jobs = response.json().get("jobs", [])

    failed_jobs = []

    for job in jobs:

        if job["conclusion"] == "failure":

            failed_jobs.append({
                "job_name": job["name"],
                "job_id": job["id"],
                "failed_steps": [
                    step["name"]
                    for step in job.get("steps", [])
                    if step.get("conclusion") == "failure"
                ]
            })

    return failed_jobs