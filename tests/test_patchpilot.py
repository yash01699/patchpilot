import os
import subprocess

import pytest

from app import config, fixer, git_ops, pipeline


# ---------- policy gate ----------

GOOD_VERDICT = {
    "needs_pr": True,
    "category": "lint_format",
    "confidence": "high",
    "root_cause": "trailing whitespace",
    "pr_title": "fix lint",
    "pr_body": "body",
    "edits": [{"path": "a.py", "old": "x = 1  \n", "new": "x = 1\n"}],
}


@pytest.fixture
def allow_all(monkeypatch):
    monkeypatch.setenv("PATCHPILOT_ALLOWED_REPOS", "acme/*")


def test_policy_opens_pr_for_good_verdict(allow_all):
    assert fixer.policy(GOOD_VERDICT, "acme/widgets") == (True, "")


def test_policy_blocks_repo_not_on_allowlist(allow_all):
    ok, reason = fixer.policy(GOOD_VERDICT, "someone/else")
    assert not ok and "PATCHPILOT_ALLOWED_REPOS" in reason


def test_policy_empty_allowlist_blocks_everything(monkeypatch):
    monkeypatch.delenv("PATCHPILOT_ALLOWED_REPOS", raising=False)
    assert fixer.policy(GOOD_VERDICT, "acme/widgets")[0] is False


@pytest.mark.parametrize("override, expected_word", [
    ({"needs_pr": False, "root_cause": "runner timed out"}, "runner timed out"),
    ({"category": "infra_flaky"}, "not PR-worthy"),
    ({"confidence": "low"}, "low"),
    ({"edits": []}, "no edits"),
])
def test_policy_blocks_non_fix_cases(allow_all, override, expected_word):
    ok, reason = fixer.policy({**GOOD_VERDICT, **override}, "acme/widgets")
    assert not ok
    assert expected_word in reason


def test_allowlist_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("PATCHPILOT_ALLOWED_REPOS", "Acme/Widgets")
    assert config.repo_is_allowed("acme/widgets")


# ---------- path safety and edit application ----------

@pytest.mark.parametrize("path, ok", [
    ("app/main.py", True),
    ("../etc/passwd", False),
    ("/etc/passwd", False),
    ("a/../../b", False),
    (".git/config", False),
    ("", False),
])
def test_safe_relative_path(path, ok):
    assert git_ops.safe_relative_path(path) is ok


def test_apply_edits_requires_unique_anchor(tmp_path):
    (tmp_path / "f.py").write_text("x = 1\nx = 1\n")
    with pytest.raises(git_ops.GitError, match="matched 2 times"):
        git_ops.apply_edits(str(tmp_path), [{"path": "f.py", "old": "x = 1", "new": "x = 2"}])


def test_apply_edits_rejects_missing_file_and_traversal(tmp_path):
    with pytest.raises(git_ops.GitError, match="does not exist"):
        git_ops.apply_edits(str(tmp_path), [{"path": "nope.py", "old": "a", "new": "b"}])
    with pytest.raises(git_ops.GitError, match="unsafe path"):
        git_ops.apply_edits(str(tmp_path), [{"path": "../x", "old": "a", "new": "b"}])


def test_apply_edits_replaces_single_match(tmp_path):
    (tmp_path / "f.py").write_text("def f():\n    return 1\n")
    git_ops.apply_edits(str(tmp_path), [{"path": "f.py", "old": "return 1", "new": "return 2"}])
    assert (tmp_path / "f.py").read_text() == "def f():\n    return 2\n"


# ---------- real git: clone at sha, edit, commit, push to a bare remote ----------

def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def test_clone_edit_push_roundtrip(tmp_path):
    bare = tmp_path / "remote.git"
    src = tmp_path / "src"
    _git("init", "--bare", "-q", "-b", "main", str(bare), cwd=tmp_path)
    _git("init", "-q", "-b", "main", str(src), cwd=tmp_path)
    (src / "a.py").write_text("x = 1  \n")
    _git("add", ".", cwd=src)
    _git("commit", "-q", "-m", "init", cwd=src)
    _git("remote", "add", "origin", str(bare), cwd=src)
    _git("push", "-q", "origin", "main", cwd=src)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=src, capture_output=True,
                         text=True, check=True).stdout.strip()

    with git_ops.clone_at(str(bare), sha, token="unused-for-local") as workdir:
        assert git_ops.tracked_files(workdir) == ["a.py"]
        git_ops.apply_edits(workdir, [{"path": "a.py", "old": "x = 1  \n", "new": "x = 1\n"}])
        git_ops.commit_and_push(workdir, "patchpilot/fix-1", "fix lint", token="unused-for-local")

    branches = subprocess.run(["git", "branch", "--list", "patchpilot/fix-1"], cwd=bare,
                              capture_output=True, text=True).stdout
    assert "patchpilot/fix-1" in branches
    shown = subprocess.run(["git", "show", "patchpilot/fix-1:a.py"], cwd=bare,
                           capture_output=True, text=True).stdout
    assert shown == "x = 1\n"


# ---------- pipeline guards (no network, no model) ----------

RUN = {"id": 9, "html_url": "https://github.com/acme/widgets/actions/runs/9", "head_sha": "abc",
       "head_branch": "main", "head_repository": {"full_name": "acme/widgets"}}
JOBS = [{"job_name": "lint", "job_id": 1, "failed_steps": ["Run ruff"]}]


def test_pipeline_ignores_patchpilot_branches():
    run = {**RUN, "head_branch": "patchpilot/fix-5"}
    assert pipeline.process("acme/widgets", run, JOBS) is None


def test_pipeline_without_api_key_sends_triage_only(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    report = pipeline.process("acme/widgets", RUN, JOBS)
    assert report["pr_url"] is None
    assert "ANTHROPIC_API_KEY" in report["pr_skipped"]
    assert report["findings"], "keyword triage should still produce findings"


def test_pipeline_skips_fork_runs(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("PATCHPILOT_ALLOWED_REPOS", "acme/*")
    run = {**RUN, "head_repository": {"full_name": "someone/fork"}}
    report = pipeline.process("acme/widgets", run, JOBS)
    assert report["pr_url"] is None and "fork" in report["pr_skipped"]


def test_pipeline_skips_repo_outside_allowlist(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.delenv("PATCHPILOT_ALLOWED_REPOS", raising=False)
    report = pipeline.process("acme/widgets", RUN, JOBS)
    assert report["pr_url"] is None and "ALLOWED_REPOS" in report["pr_skipped"]


# ---------- model call shape (SDK mocked, no spend) ----------

class _Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class _Message:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop_reason


class _FakeStream:
    def __init__(self, message, sink):
        self._message, self._sink = message, sink

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._message


def test_ask_model_sends_expected_request(monkeypatch):
    import json as _json
    sent = {}

    class FakeMessages:
        def stream(self, **kwargs):
            sent.update(kwargs)
            return _FakeStream(_Message(_json.dumps(GOOD_VERDICT)), sent)

    class FakeClient:
        def __init__(self, *a, **k):
            self.messages = FakeMessages()

    monkeypatch.setattr(fixer.anthropic, "Anthropic", FakeClient)
    monkeypatch.delenv("PATCHPILOT_MODEL", raising=False)

    verdict = fixer.ask_model("context")

    assert verdict == GOOD_VERDICT
    assert sent["model"] == "claude-opus-5-5"
    assert sent["thinking"] == {"type": "adaptive"}
    assert sent["output_config"]["effort"] == "high"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"] is fixer.VERDICT_SCHEMA


def test_ask_model_raises_on_refusal(monkeypatch):
    class FakeMessages:
        def stream(self, **kwargs):
            return _FakeStream(_Message("", stop_reason="refusal"), None)

    class FakeClient:
        def __init__(self, *a, **k):
            self.messages = FakeMessages()

    monkeypatch.setattr(fixer.anthropic, "Anthropic", FakeClient)
    with pytest.raises(RuntimeError, match="declined"):
        fixer.ask_model("context")
