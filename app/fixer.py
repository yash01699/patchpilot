"""Decide whether a failed run deserves a PR, and if so, draft the fix.

Flow: logs + referenced repo files -> Claude verdict (structured JSON) -> policy gate -> apply edits.
The policy gate (not the model) decides whether a PR is opened.
"""

import json
import os

import anthropic

from app import config
from app.git_ops import tracked_files

CATEGORIES = [
    "lint_format",      # formatter/linter violations with a mechanical fix
    "test_failure",     # a test fails because of a clear, local code bug
    "build_failure",    # compile/type/import error with a clear, local fix
    "dependency",       # lockfile/version problem (usually needs a human)
    "infra_flaky",      # timeouts, runner issues, network, flaky tests
    "config_secret",    # missing secrets/permissions/env config
    "other",
]

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "needs_pr": {
            "type": "boolean",
            "description": "True only if a small code change in this repo would fix the failure.",
        },
        "category": {"type": "string", "enum": CATEGORIES},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "root_cause": {"type": "string"},
        "pr_title": {"type": "string"},
        "pr_body": {"type": "string", "description": "Markdown: what failed, why, what changed."},
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Repo-relative path, as listed in the context."},
                    "old": {"type": "string", "description": "Exact text to replace, copied from the file. Must occur exactly once."},
                    "new": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old", "new"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["needs_pr", "category", "confidence", "root_cause", "pr_title", "pr_body", "edits"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You triage failed CI runs for an open-source repository and propose minimal fixes.

Set needs_pr=true only when ALL of these hold:
- The failure is caused by code, formatting, or a build/test problem in this repository.
- A small, local change to the files provided would fix it.
- You are confident the change is correct.

Otherwise set needs_pr=false and explain the root cause (flaky test, runner timeout, missing secret,
dependency upgrade that needs a human decision, failure in a file you were not given, etc.).

Rules for edits:
- Each edit replaces `old` with `new` in the file at `path`. `old` must be copied exactly from the file
  (including whitespace) and must occur exactly once in that file. Include enough surrounding lines to be unique.
- Keep edits minimal. Do not reformat unrelated code.
- Never weaken, skip, or delete tests or assertions to make them pass.
- Never edit secrets, credentials, or lockfiles unless the failure is specifically about them.
- Do not edit .github/workflows/ files unless the failure is caused by the workflow file itself.
- If you are not sure, set needs_pr=false and confidence to "low"."""


def _tail(text: str, limit: int) -> str:
    return text if len(text) <= limit else "...[truncated]...\n" + text[-limit:]


def select_context_files(workdir, logs: str, budget: int) -> dict[str, str]:
    """Return {path: content} for tracked files whose path appears in the logs, within a char budget."""
    selected: dict[str, str] = {}
    used = 0
    for path in tracked_files(workdir):
        if path not in logs and os.path.basename(path) not in logs:
            continue
        full = os.path.join(workdir, path)
        try:
            with open(full, encoding="utf-8") as fh:
                content = fh.read()
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable
        if used + len(content) > budget:
            continue
        selected[path] = content
        used += len(content)
    return selected


def build_user_message(repository: str, failed_jobs, logs_by_job: dict, files: dict[str, str]) -> str:
    parts = [f"Repository: {repository}", "", "Failed jobs and steps:"]
    for job in failed_jobs:
        parts.append(f"- {job['job_name']}: {', '.join(job['failed_steps']) or '(no step detail)'}")

    parts.append("")
    parts.append("Logs (per failed job):")
    for job in failed_jobs:
        parts.append(f"=== LOG: {job['job_name']} ===")
        parts.append(_tail(logs_by_job.get(job["job_id"], ""), config.max_log_chars()))

    parts.append("")
    parts.append("Repository files referenced in the logs (current content at the failing commit):")
    if not files:
        parts.append("(none of the files referenced in the logs were found in the repository)")
    for path, content in files.items():
        parts.append(f"=== FILE: {path} ===")
        parts.append(content)
    return "\n".join(parts)


def ask_model(user_message: str) -> dict:
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN
    with client.messages.stream(
        model=config.model(),
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={
            "effort": "high",
            "format": {"type": "json_schema", "schema": VERDICT_SCHEMA},
        },
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        raise RuntimeError("model declined to analyze this failure")
    if message.stop_reason == "max_tokens":
        raise RuntimeError("model output was truncated (max_tokens)")

    text = "".join(block.text for block in message.content if block.type == "text")
    return json.loads(text)


def policy(verdict: dict, repository: str) -> tuple[bool, str]:
    """Return (open_pr, reason_if_not). This is the single place that decides on a PR."""
    if not config.repo_is_allowed(repository):
        return False, f"{repository} is not in PATCHPILOT_ALLOWED_REPOS"
    if not verdict.get("needs_pr"):
        return False, verdict.get("root_cause") or "not a code fix"
    if verdict.get("category") not in config.pr_categories():
        return False, f"category '{verdict.get('category')}' is not PR-worthy"
    if verdict.get("confidence") == "low":
        return False, "model confidence is low"
    if not verdict.get("edits"):
        return False, "model proposed no edits"
    return True, ""
