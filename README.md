# Docs preview

GitHub Actions for previews of documentation sites built with [Zensical](https://zensical.org/).

![The cgt-calc.uk preview lists two changed pages and shows new wording in green beside the old wording struck through in red.](docs/compare.png)

Use [Preview](#preview) to build both revisions from a script, or [Compare](#compare) if your workflow already builds both sites. Both actions help reviewers see what a pull request changes.

- added text is green, removed text is red, and a link with a new address or text with new formatting has a dashed outline
- a switch in the header hides the changes and shows the page as it will be published
- arrows lead to the previous and next change
- a list in the header links to every changed or new page

The actions compare the main content of each page. A changed style or menu is not marked, and neither is an image replaced under the same file name. Changed images and styles are listed in the [JSON summary](#summary).

Serve the whole preview site from the root of its domain. Keep deployment credentials in a separate workflow. Both actions run without secrets.

Both actions use `uv run --frozen` to run the comparator with its own Python requirement and the dependencies in [its lockfile](compare/compare.py.lock). Your project's resolver settings apply to your builds. The actions unset `UV_PYTHON` and `UV_EXCLUDE_NEWER` only for the comparison.

## Preview

`KapJI/docs-preview/preview` builds the pull request merge commit and its first parent. Upload the directory the action selects, even when the comparison fails.

```yaml
on: pull_request

permissions:
  contents: read

jobs:
  preview:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 2
          persist-credentials: false
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
      - uses: KapJI/docs-preview/preview@COMMIT
        id: preview
        with:
          build: docs/build.sh
          site: docs/site
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: site
          path: ${{ steps.preview.outputs.site }}
          if-no-files-found: error
```

Replace `COMMIT` with a full commit SHA that includes `preview`. Use a Linux runner and the default `pull_request` merge commit. Fetch at least two commits of history and omit `filter` and `sparse-checkout` so the local clone has the files it needs to build the base. Install `uv` and any shared build tools before the action. If `uv` is missing, the step fails before either build starts.

Set `build` to the path of an executable script. Each revision runs its own script with the working directory and `GITHUB_WORKSPACE` set to that revision's root.

Each build gets a private `GITHUB_OUTPUT` file. The action exposes only the four outputs listed below. If your script needs to pass a value to a later step, write it to `GITHUB_ENV`. Only the pull request build's writes to `GITHUB_ENV`, `GITHUB_PATH` and `GITHUB_STEP_SUMMARY` reach the workflow.

Prepare dependencies, initialize any required submodules and generate files inside the script. The base starts in a fresh local clone, so it won't inherit `node_modules`, `.venv` or generated files from earlier steps. For example, run `npm ci` inside the script so each build uses its own lockfile.

The base clone uses the GitHub repository URL as `origin` so relative submodule URLs resolve against the same repository. It leaves Git LFS files as pointers. If your docs need those files, run `git lfs pull` in the build script. The action doesn't copy checkout credentials, so private submodules and LFS objects that require authentication may be unavailable.

Set `site` to the output directory, or omit it for `site/`. Both inputs are relative to the repository root. The output directory must be absent or empty before the build and contain at least one HTML page afterwards. Use regular files and directories only. The action rejects symlinks in either input path and in the built site.

| Output | Value |
| --- | --- |
| `site` | Absolute path to the directory to upload. |
| `digest` | Absolute path to `digest.txt` for the original pull request build, before marking. |
| `summary` | Absolute path to [`changes.json`](#summary), or an empty string on fallback. |
| `status` | `marked` for a copy with changes highlighted, `plain` for a successful comparison with no pages to mark, or `fallback` if the comparison could not finish. |

If the base checkout is incomplete, the base build fails or the comparison fails, the action warns and returns the original pull request site. This also happens when the pull request introduces the build script. Cancellation (`SIGINT` or `SIGTERM`), a failed pull request build, an invalid pull request site or a digest failure stops the step.

To check whether the pull request changes the built docs, compare `digest.txt` with the digest of the unmarked base build. A `plain` preview can still have removed pages or changed assets. The digest is the SHA-256 of the `sha256sum` lines for all files sorted by path with `LC_ALL=C`. Paths always start with `site/`, even for a custom output directory.

To skip redeploying an identical preview, hash the directory returned by `steps.preview.outputs.site` and compare it with the last deployed preview. A retry can replace a fallback with highlighted changes while `digest.txt` stays the same. Even two `marked` previews can show different highlights if the base changes.

## Compare

Build the site twice, from the base branch and from the pull request, and run the action before you upload the result. [Install uv](https://github.com/astral-sh/setup-uv) first. The action needs no secrets, so run it in the `pull_request` workflow.

```yaml
- uses: KapJI/docs-preview/compare@COMMIT
  with:
    old: site-base
    new: site
    summary: changes.json
```

Replace `COMMIT` with a full commit SHA. The action changes the `new` folder, so use it for previews only.

## Summary

`changes.json` lists what changed:

```json
{
  "pages": [{ "url": "/usage/", "title": "Usage", "status": "changed" }],
  "removed": ["/old-page/"],
  "files": ["stylesheets/extra.css"]
}
```

`status` is `changed` or `added`.

## Development

Use [uv](https://docs.astral.sh/uv/) to check that the lockfile matches the comparator and run both test suites.

```sh
uv lock --check --script compare/compare.py
uv run tests/test_compare.py
uv run tests/test_preview.py
```
