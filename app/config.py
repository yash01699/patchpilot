"""Runtime settings, read at call time so .env is always loaded first."""

import fnmatch
import os

from dotenv import load_dotenv

load_dotenv()

# Failure categories that are worth a PR. Anything else gets a Slack report only.
DEFAULT_PR_CATEGORIES = "lint_format,test_failure,build_failure"

BRANCH_PREFIX = "patchpilot/"


def _csv(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def allowed_repos() -> list[str]:
    """Glob patterns (e.g. 'owner/repo', 'owner/*') of repos PatchPilot may open PRs against.

    Empty means no repo is allowed, so PRs are never opened by accident.
    """
    return _csv("PATCHPILOT_ALLOWED_REPOS")


def repo_is_allowed(repository: str) -> bool:
    return any(fnmatch.fnmatchcase(repository.lower(), pat.lower()) for pat in allowed_repos())


def pr_categories() -> set[str]:
    return set(_csv("PATCHPILOT_PR_CATEGORIES", DEFAULT_PR_CATEGORIES))


def model() -> str:
    return os.getenv("PATCHPILOT_MODEL", "claude-opus-5-5")


def max_log_chars() -> int:
    return int(os.getenv("PATCHPILOT_MAX_LOG_CHARS", "40000"))


def max_context_chars() -> int:
    return int(os.getenv("PATCHPILOT_MAX_CONTEXT_CHARS", "150000"))


def anthropic_configured() -> bool:
    # The SDK also accepts ANTHROPIC_AUTH_TOKEN / `ant auth login`; this is only a fast check.
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
