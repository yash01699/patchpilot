# PatchPilot

When a GitHub Actions run fails, PatchPilot reads the failed logs, decides whether it is a
code problem a PR can fix, and then:

- **If yes** (lint/format, test, or build failures with a clear local fix): opens a **draft PR** with the fix on a `patchpilot/fix-<run>` branch, then posts the PR link to Slack.
- **If no** (flaky tests, runner timeouts, missing secrets, dependency decisions, etc.): posts the root cause and suggested action to Slack, with no PR.

Target repos need no code changes. PatchPilot runs as a separate service and receives webhooks from any repo you connect.

## Setup

```bash
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
cp .env.example .env   # then fill in the values
./.venv/bin/uvicorn app.main:app --port 8000
```

Expose port 8000 to the internet (for example `ngrok http 8000`). The webhook URL is `https://<host>/webhooks/github`.

## Connect a repo (plug and play)

1. Add the repo to `PATCHPILOT_ALLOWED_REPOS` in `.env` (for example `your-org/*`). Empty means no PRs.
2. In the repo: **Settings → Webhooks → Add webhook**
   - Payload URL: `https://<host>/webhooks/github`
   - Content type: `application/json`
   - Secret: the value of `GITHUB_WEBHOOK_SECRET`
   - Events: **Workflow runs**
3. Make sure your `GITHUB_TOKEN` (fine-grained PAT) has access to that repo with: Actions (read), Contents (read & write), Pull requests (read & write), Metadata (read).

To open PRs only for certain failure types, set `PATCHPILOT_PR_CATEGORIES` (default `lint_format,test_failure,build_failure`).

## Safety

- Webhooks are verified with HMAC-SHA256 against `GITHUB_WEBHOOK_SECRET`.
- PRs are only opened on repos in `PATCHPILOT_ALLOWED_REPOS`.
- PRs are always drafts. A human reviews and merges.
- Runs on `patchpilot/*` branches are ignored, so a fix's own CI cannot trigger another fix.
- Runs from forks are reported to Slack but never fixed, since the fix cannot be pushed to a fork.
- Edits are exact search/replace. Each anchor must match exactly once, and paths cannot leave the repo.
- The model is told not to weaken tests or touch secrets or workflow files. Its output still goes through the policy gate and the PR review.

## Tests

```bash
./.venv/bin/python -m pytest -q tests
```
