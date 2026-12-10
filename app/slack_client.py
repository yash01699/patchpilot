import os

import requests


def _format(report) -> str:
    lines = [
        "*PatchPilot Failure Report*",
        f"*Repository:* {report['repository']}",
        f"*Workflow:* <{report['run_url']}|View GitHub run>",
    ]

    if report.get("category"):
        lines.append(f"*Category:* {report['category']}")
    if report.get("root_cause"):
        lines.append(f"*Root cause:* {report['root_cause']}")

    if report.get("pr_url"):
        lines.append(f"*Fix:* Draft PR opened: <{report['pr_url']}|review it here>")
    elif report.get("pr_skipped"):
        lines.append(f"*Fix:* No PR. {report['pr_skipped']}")

    findings = report.get("findings") or []
    if findings:
        lines.append("")
        for finding in findings:
            lines.append(
                f"*Failed job:* {finding['job']} / *step:* {finding['step']} "
                f"-> {finding['cause']}"
            )
    return "\n".join(lines)


def send_slack_message(report):
    # Read at call time, not import time (main.py loads .env after imports).
    webhook = os.getenv("SLACK_WEBHOOK_URL")
    if not webhook:
        raise RuntimeError("SLACK_WEBHOOK_URL is not set")

    response = requests.post(webhook, json={"text": _format(report)}, timeout=15)
    response.raise_for_status()
