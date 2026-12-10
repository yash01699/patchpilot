"""Local git operations on a throwaway clone. The token never goes into a remote URL or log line."""

import base64
import os
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import PurePosixPath

COMMIT_AUTHOR = ["-c", "user.name=PatchPilot", "-c", "user.email=patchpilot@users.noreply.github.com"]


class GitError(RuntimeError):
    pass


def _run(args, cwd, token=None):
    cmd = ["git"]
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        cmd += ["-c", f"http.extraheader=Authorization: basic {basic}"]
    cmd += args
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        # Scrub the token in case git echoed anything back.
        message = (result.stderr or result.stdout).strip()
        if token:
            message = message.replace(token, "***")
        raise GitError(f"git {args[0]} failed: {message}")
    return result.stdout


@contextmanager
def clone_at(clone_url, sha, token):
    """Clone the repo into a temp dir, check out `sha`, and yield the path."""
    with tempfile.TemporaryDirectory(prefix="patchpilot-") as workdir:
        _run(["clone", "--quiet", clone_url, workdir], cwd=None, token=token)
        _run(["checkout", "--quiet", "--detach", sha], cwd=workdir)
        yield workdir


def tracked_files(workdir) -> list[str]:
    return _run(["ls-files"], cwd=workdir).splitlines()


def safe_relative_path(path: str) -> bool:
    """Reject absolute paths and anything that climbs out of the repo."""
    if not path or path.startswith("/") or "\\" in path:
        return False
    parts = PurePosixPath(path).parts
    return ".." not in parts and ".git" not in parts


def commit_and_push(workdir, branch, message, token) -> None:
    _run(["checkout", "-b", branch], cwd=workdir)
    _run(["add", "--all"], cwd=workdir)
    _run([*COMMIT_AUTHOR, "commit", "--quiet", "-m", message], cwd=workdir)
    _run(["push", "--quiet", "origin", f"HEAD:refs/heads/{branch}"], cwd=workdir, token=token)


def apply_edits(workdir, edits) -> None:
    """Apply exact search/replace edits. Each `old` must match exactly once in its file."""
    for edit in edits:
        path = edit["path"]
        if not safe_relative_path(path):
            raise GitError(f"refusing unsafe path: {path!r}")
        full = os.path.join(workdir, path)
        if not os.path.isfile(full):
            raise GitError(f"edit targets a file that does not exist: {path}")
        with open(full, encoding="utf-8") as fh:
            content = fh.read()
        count = content.count(edit["old"])
        if count != 1:
            raise GitError(f"edit anchor matched {count} times in {path} (need exactly 1)")
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content.replace(edit["old"], edit["new"], 1))
