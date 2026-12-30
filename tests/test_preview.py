# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest==9.0.2"]
# ///
"""Run with: uv run tests/test_preview.py"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "preview/preview.py"
PAGE = '<html><head></head><body><article class="md-content__inner"><h1>Guide</h1><p>{}</p></article></body></html>'
BUILD = f"""mkdir -p docs/site
echo '{PAGE.format("Use the old setting.")}' > docs/site/index.html
cp version docs/site/version.txt
"""


def git(folder, *args):
    return subprocess.check_output(["git", *args], cwd=folder, text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    git(source, "config", "user.name", "Test")
    git(source, "config", "user.email", "test@example.org")

    def prepare(new, old=BUILD, depth=2):
        script = source / "build guide"
        script.write_text("#!/bin/sh -e\n" + old)
        script.chmod(0o755)
        (source / "version").write_text("before")
        git(source, "add", ".")
        git(source, "commit", "-qm", "Original")
        git(source, "switch", "-qc", "feature")
        script.write_text("#!/bin/sh -e\n" + new)
        git(source, "commit", "--allow-empty", "-qam", "Change guide")
        git(source, "switch", "-q", "main")
        (source / "version").write_text("after")
        git(source, "commit", "-qam", "Advance base")
        git(source, "merge", "-q", "--no-ff", "-m", "Merge", "feature")
        root = tmp_path / "pull request"
        git(tmp_path, "clone", "-q", "--depth", str(depth), source.as_uri(), str(root))
        git(root, "checkout", "-q", "--detach")
        monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
        monkeypatch.setenv("GITHUB_REF", "refs/pull/1/merge")
        monkeypatch.setenv("GITHUB_SERVER_URL", "https://git.example.org")
        monkeypatch.setenv("GITHUB_REPOSITORY", "org/docs")
        monkeypatch.setenv("GITHUB_SHA", git(root, "rev-parse", "HEAD"))
        monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
        monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
        monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
        return root

    return prepare


def preview(script="build guide", site="docs/site", error=None):
    result = subprocess.run([sys.executable, "-I", SCRIPT, script, site], check=False, capture_output=True, text=True)
    output = Path(os.environ["GITHUB_OUTPUT"])
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stderr
        assert not output.exists()
        return
    assert result.returncode == 0, result.stderr
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert ("::warning" in result.stdout) == (values["status"] == "fallback")
    return values


def test_marks_a_copy_and_hashes_the_original(checkout):
    build = 'cd "$GITHUB_WORKSPACE"\n' + BUILD + "echo css > docs/site/Z.css"
    root = checkout(build.replace("old", "new"), build)
    values = preview()
    original = root / "docs/site"
    page = PAGE.format("Use the new setting.") + "\n"
    assert values["status"] == "marked"
    assert (original / "index.html").read_text() == page
    assert not (original / "_docs-preview").exists()
    assert git(root, "rev-parse", "HEAD") == os.environ["GITHUB_SHA"]
    marked = (Path(values["site"]) / "index.html").read_text()
    assert "<del>old" in marked and "<ins>new" in marked
    # Both builds include the change made on main after the feature branched.
    assert json.loads(Path(values["summary"]).read_text()) == {
        "pages": [{"url": "/", "title": "Guide", "status": "changed"}],
        "files": [],
        "removed": [],
    }
    checksums = hashlib.sha256(b"css\n").hexdigest() + "  site/Z.css\n"
    checksums += f"{hashlib.sha256(page.encode()).hexdigest()}  site/index.html\n"
    checksums += f"{hashlib.sha256(b'after').hexdigest()}  site/version.txt\n"
    assert Path(values["digest"]).read_text() == hashlib.sha256(checksums.encode()).hexdigest() + "\n"


@pytest.mark.parametrize(
    "old, new, removed, files",
    [
        ("", "", [], []),
        ("", "echo text > docs/site/a.css", [], ["a.css"]),
        ("cp docs/site/index.html docs/site/old.html", "", ["/old.html"], []),
    ],
)
def test_plain_site_can_have_changes(checkout, old, new, removed, files):
    root = checkout(BUILD + new, BUILD + old)
    values = preview()
    assert values["status"] == "plain"
    assert Path(values["site"]) == root / "docs/site"
    assert json.loads(Path(values["summary"]).read_text()) == {"pages": [], "removed": removed, "files": files}


def test_uv_settings_apply_only_to_project_builds(checkout, monkeypatch):
    monkeypatch.setenv("UV_PYTHON", "3.10")
    monkeypatch.setenv("UV_EXCLUDE_NEWER", "2025-01-01")
    monkeypatch.setenv("UV_RESOLUTION", "lowest")
    monkeypatch.setenv("UV_PRERELEASE", "allow")
    monkeypatch.setenv("UV_FORK_STRATEGY", "fewest")
    build = 'test "$UV_PYTHON" = 3.10\ntest "$UV_EXCLUDE_NEWER" = 2025-01-01\n' + BUILD
    checkout(build.replace("old", "new"), build)
    assert preview()["status"] == "marked"


@pytest.mark.parametrize("output", ["version=old\n", "version=old", "version<<EOF\nold\n"])
def test_build_outputs_are_private_and_only_pr_updates_workflow(checkout, monkeypatch, tmp_path, output):
    for name in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_STEP_SUMMARY"):
        monkeypatch.setenv(name, str(tmp_path / name))
    build = f"""{BUILD}
echo "VERSION=old" >> "$GITHUB_ENV"
echo "/tools/old" >> "$GITHUB_PATH"
test ! -s "$GITHUB_OUTPUT"
printf '%s' '{output}' >> "$GITHUB_OUTPUT"
echo "Built old" >> "$GITHUB_STEP_SUMMARY"
"""
    checkout(build.replace("old", "new"), build)
    values = preview()
    assert values["status"] == "marked"
    assert set(values) == {"site", "digest", "summary", "status"}
    assert (Path(values["site"]) / "index.html").is_file()
    assert (tmp_path / "GITHUB_ENV").read_text() == "VERSION=new\n"
    assert (tmp_path / "GITHUB_PATH").read_text() == "/tools/new\n"
    assert (tmp_path / "GITHUB_STEP_SUMMARY").read_text() == "Built new\n"


def test_base_origin_uses_the_repository_url_without_checkout_credentials(checkout):
    old = 'test "$(git remote get-url origin)" = https://git.example.org/org/docs.git\n' + BUILD
    root = checkout(BUILD.replace("old", "new"), old)
    origin = "https://user:example@git.example.org/org/docs.git"
    git(root, "remote", "set-url", "origin", origin)
    assert preview()["status"] == "marked"
    assert git(root, "remote", "get-url", "origin") == origin


def test_line_ending_mismatch_does_not_hide_changes(checkout, tmp_path, monkeypatch):
    (tmp_path / "source/page.md").write_bytes(b"Page\r\n")
    checkout(BUILD.replace("old", "new"))
    # Apply the rule after committing so Git doesn't normalize the test file on add.
    (tmp_path / "git").mkdir()
    (tmp_path / "git/attributes").write_text("*.md text eol=lf\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert preview()["status"] == "marked"


def test_only_base_checkout_skips_lfs_downloads(checkout, monkeypatch, tmp_path):
    monkeypatch.delenv("GIT_LFS_SKIP_SMUDGE", raising=False)
    build = 'test -z "$GIT_LFS_SKIP_SMUDGE"\n' + BUILD
    checkout(build.replace("old", "new"), build)
    # Use a required smudge filter so the test runs without an LFS server.
    attributes = tmp_path / "attributes"
    attributes.write_text("version filter=download\n")
    config = tmp_path / "gitconfig"
    config.write_text(f"""[core]
    attributesFile = "{attributes}"
[filter "download"]
    required = true
    clean = cat
    smudge = test "$GIT_LFS_SKIP_SMUDGE" = 1 && cat
""")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    assert preview()["status"] == "marked"


@pytest.mark.parametrize("signal", ["INT", "TERM"])
def test_base_cancellation_stops_preview(checkout, signal):
    checkout(BUILD, f"kill -{signal} $$")
    preview(error=f"SIG{signal}")


@pytest.mark.parametrize("old, depth", [("exit 1", 2), ("kill -KILL $$", 2), (BUILD, 1)])
def test_missing_or_broken_base(checkout, old, depth):
    root = checkout(BUILD, old, depth)
    values = preview()
    assert values["status"] == "fallback" and values["summary"] == ""
    assert Path(values["site"]) == root / "docs/site"
    assert Path(values["digest"]).is_file()


def test_incomplete_base_is_rejected_even_if_build_tolerates_missing_files(checkout, monkeypatch, tmp_path):
    build = BUILD.replace("cp version", "test ! -f version || cp version")
    root = checkout(build, build)
    # Simulate a successful checkout with a missing tracked file, as in a blobless clone.
    template = tmp_path / "template"
    (template / "hooks").mkdir(parents=True)
    hook = template / "hooks/post-checkout"
    hook.write_text("#!/bin/sh\nmv version ../missing-version\n")
    hook.chmod(0o755)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(template))
    values = preview()
    assert values["status"] == "fallback" and values["summary"] == ""
    assert (Path(values["site"]) / "version.txt").read_text() == "after"
    assert Path(values["site"]) == root / "docs/site"


def test_missing_uv_fails_before_building(checkout, monkeypatch, tmp_path):
    root = checkout(BUILD)
    for tool in ["git", "mkdir", "cp", "bash", "find", "sort", "xargs", "sha256sum", "sed", "cut"]:
        (tmp_path / tool).symlink_to(shutil.which(tool))
    monkeypatch.setenv("PATH", str(tmp_path))
    preview(error="Install uv")
    assert not (root / "docs").exists()


def test_comparison_fails_after_writing_summary(checkout):
    # The HTML parser accepts the missing end tag, but the page writer needs it.
    build = BUILD + "mkdir docs/site/sub\ncp docs/site/index.html docs/site/sub/index.html"
    root = checkout(build.replace("old", "new") + "\nsed -i 's|</article>||' docs/site/sub/index.html", build)
    values = preview()
    assert values["status"] == "fallback" and values["summary"] == ""
    assert Path(values["site"]) == root / "docs/site"
    temp = Path(values["digest"]).parent
    assert (temp / "changes.json").is_file()
    assert "<ins>new" in (temp / "marked/index.html").read_text()
    assert (root / "docs/site/index.html").read_text() == PAGE.format("Use the new setting.") + "\n"


@pytest.mark.parametrize(
    "build, error",
    [
        ("exit 42", "exit status 42"),
        ("mkdir -p docs/site", "No HTML pages"),
        (BUILD + "ln -s / docs/site/link", "regular files"),
        (BUILD + "mkfifo docs/site/pipe", "regular files"),
        ("mkdir docs && ln -s .. docs/site", "Unexpected symlink"),
    ],
)
def test_invalid_pr_build_is_fatal(checkout, build, error):
    checkout(build)
    preview(error=error)


def test_rejects_invalid_inputs_before_building(checkout, monkeypatch):
    root = checkout(BUILD)
    for site in (".", "/tmp", "../outside", "site\nstatus=marked"):
        preview(site=site, error="inside the repository")
    (root / "link").symlink_to(root.parent)
    preview(site="link/site", error="Unexpected symlink")
    preview(script="build guide; exit 0", error="executable build script")
    (root / "existing").mkdir()
    (root / "existing/stale.html").touch()
    preview(site="existing", error="empty output directory")
    monkeypatch.setenv("GITHUB_SHA", git(root, "rev-parse", "HEAD^1"))
    preview(error="GITHUB_SHA")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request_target")
    preview(error="pull_request merge checkout")
    assert not (root / "docs").exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
