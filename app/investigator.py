def investigate_failure(jobs):

    if not jobs:
        return {
            "status": "UNKNOWN",
            "root_cause": "No failed jobs were identified.",
            "recommendation": "Inspect the workflow run manually."
        }

    findings = []

    for job in jobs:

        failed_steps = job["failed_steps"]

        for step in failed_steps:

            step_lower = step.lower()

            if "test" in step_lower:
                cause = "Test execution failure"
                recommendation = (
                    "Inspect the failing test and recent code changes."
                )

            elif "build" in step_lower:
                cause = "Build failure"
                recommendation = (
                    "Inspect compilation errors and dependencies."
                )

            elif "lint" in step_lower:
                cause = "Code quality check failure"
                recommendation = (
                    "Review formatting and linting violations."
                )

            else:
                cause = "Unclassified pipeline failure"
                recommendation = (
                    "Inspect the job logs to identify the root cause."
                )

            findings.append({
                "job": job["job_name"],
                "step": step,
                "cause": cause,
                "recommendation": recommendation
            })

    return {
        "status": "INVESTIGATED",
        "findings": findings
    }