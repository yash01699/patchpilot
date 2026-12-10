import os
import requests

SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL")


def send_slack_message(report):

    findings = report.get("findings", [])

    message = (
        f"*PatchPilot Failure Report*\n"
        f"*Repository:* {report['repository']}\n"
        f"*Status:* {report['status']}\n"
        f"*Workflow:* <{report['run_url']}|View GitHub run>\n\n"
    )

    if not findings:
        message += (
            f"*Root cause:* {report.get('root_cause')}\n"
            f"*Recommendation:* {report.get('recommendation')}"
        )

    else:
        for finding in findings:

            message += (
                f"*Failed job:* {finding['job']}\n"
                f"*Failed step:* {finding['step']}\n"
                f"*Likely cause:* {finding['cause']}\n"
                f"*Suggested action:* {finding['recommendation']}\n\n"
            )

    response = requests.post(
        SLACK_WEBHOOK_URL,
        json={"text": message},
        timeout=15
    )

    response.raise_for_status()