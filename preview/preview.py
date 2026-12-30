"""Prepare a pull request preview without modifying the original build."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

COMPARE = Path(__file__).resolve().parents[1] / "compare/compare.py"


def base_commit():
    if os.environ["GITHUB_EVENT_NAME"] != "pull_request" or not re.fullmatch(
        r"refs/pull/[0-9]+/merge", os.environ["GITHUB_REF"]
    ):
        raise ValueError("preview needs a pull_request merge checkout")
    head, *parents = subprocess.check_output(["git", "rev-list", "--parents", "-1", "HEAD"], text=True).split()
    if head != os.environ["GITHUB_SHA"]:
        raise ValueError("Check out the pull request merge commit (GITHUB_SHA)")
    return parents[0] if parents else None


def checked_path(root, name):
    path = Path(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\n" in name or "\r" in name:
        raise ValueError(f"Expected a path inside the repository, got {name!r}")
    current = root
    for part in path.parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"Unexpected symlink: {current}")
    return current


def build(root, script, site, *, command_dir=None):
    executable = checked_path(root, script)
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError(f"Expected an executable build script: {executable}")
    folder = checked_path(root, site)
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"The build needs an empty output directory: {folder}")
    env = {**os.environ, "GITHUB_WORKSPACE": str(root)}
    if command_dir is not None:
        # Only the pull request build should affect later workflow steps.
        for name in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_STEP_SUMMARY"):
            path = command_dir / name
            path.touch()
            env[name] = str(path)
    # An unfinished output from either build would corrupt the action's own outputs.
    with tempfile.NamedTemporaryFile(dir=os.environ["RUNNER_TEMP"]) as output:
        env["GITHUB_OUTPUT"] = output.name
        subprocess.run([executable], cwd=root, env=env, check=True)
    folder = checked_path(root, site)
    has_html = False
    pending = [folder]
    while pending:
        for path in pending.pop().iterdir():
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError(f"Expected only regular files and directories in the site: {path}")
            if path.is_dir():
                pending.append(path)
            elif path.suffix == ".html":
                has_html = True
    if not has_html:
        raise ValueError(f"No HTML pages in {folder}")
    return folder


def write_digest(site, digest):
    # Existing deployments hash the output of sha256sum with a literal site/ prefix.
    pipeline = r"""
        export LC_ALL=C
        find . -type f -print0 | sort -z | xargs -0 sha256sum |
          sed 's|  \./|  site/|' | sha256sum | cut -d' ' -f1
    """
    with digest.open("wb") as output:
        subprocess.run(["bash", "-eo", "pipefail", "-c", pipeline], cwd=site, stdout=output, check=True)


def compare(old, new, summary):
    subprocess.run(
        ["uv", "run", "--frozen", "--script", COMPARE, "--old", old, "--new", new, "--summary", summary],
        env={k: v for k, v in os.environ.items() if k not in ("UV_PYTHON", "UV_EXCLUDE_NEWER")},
        check=True,
    )
    data = json.loads(summary.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("pages", "removed", "files")):
        raise ValueError("Invalid comparison summary")
    return bool(data["pages"])


def main(script, site):
    if not shutil.which("uv"):
        raise ValueError("Install uv before running preview, for example with astral-sh/setup-uv.")
    root = Path(os.environ["GITHUB_WORKSPACE"]).resolve()
    os.chdir(root)
    parent = base_commit()
    original = build(root, script, site)
    temp = Path(tempfile.mkdtemp(prefix="docs-preview-", dir=os.environ["RUNNER_TEMP"]))
    digest = temp / "digest.txt"
    write_digest(original, digest)

    base = temp / "base"
    marked = temp / "marked"
    summary = temp / "changes.json"
    stage = "Checking out the base"
    try:
        if parent is None:
            raise ValueError("Missing first parent. Set fetch-depth: 2 on actions/checkout.")
        # A local clone leaves no worktree registration in the caller's repository.
        subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout", root, base], check=True)
        # Resolve relative submodule URLs against GitHub without copying checkout credentials.
        origin = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}.git"
        subprocess.run(["git", "remote", "set-url", "origin", origin], cwd=base, check=True)
        subprocess.run(
            ["git", "checkout", "--quiet", "--detach", parent],
            cwd=base,
            env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"},
            check=True,
        )
        # Git can report success even when a partial clone lacks blobs for the base.
        if subprocess.check_output(["git", "ls-files", "--deleted"], cwd=base):
            raise ValueError("Tracked files are missing from the base. Use checkout without filter or sparse-checkout.")
        stage = "Building the base"
        old = build(base, script, site, command_dir=temp)
        stage = "Copying the pull request site"
        shutil.copytree(original, marked)
        stage = "Comparing the sites"
        status = "marked" if compare(old, marked, summary) else "plain"
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.returncode in (-signal.SIGINT, -signal.SIGTERM):
            raise
        print(f"::warning title=Docs preview::{stage} failed. Using the unmarked site. See the preview step log.")
        print(error, file=sys.stderr)
        status = "fallback"

    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"site={marked if status == 'marked' else original}", file=output)
        print(f"digest={digest}", file=output)
        print(f"summary={summary if status != 'fallback' else ''}", file=output)
        print(f"status={status}", file=output)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
