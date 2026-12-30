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

Replace `COMMIT` with a full commit SHA that includes `preview`. Use a Linux runner with the default `pull_request` checkout. Install `uv` and your project's build tools before the action.

Set `build` to the path of an executable script. Each revision runs its own script from its repository root. Use the current directory for paths inside the script because `GITHUB_WORKSPACE` still points to the pull request checkout during the base build.

Set `site` to the output directory, or omit it for `site/`. Both inputs are relative to the repository root. The output directory must be absent or empty before the build and contain at least one HTML page afterwards. Use regular files and directories only. The action rejects symlinks in either input path and in the built site.

| Output | Value |
| --- | --- |
| `site` | Absolute path to the directory to upload. |
| `digest` | Absolute path to `digest.txt` for the original pull request build, before marking. |
| `summary` | Absolute path to [`changes.json`](#summary), or an empty string on fallback. |
| `status` | `marked` for a copy with changes highlighted, `plain` for a successful comparison with no pages to mark, or `fallback` if the comparison could not finish. |

If the base revision lacks the script, the base build fails or the comparison fails, the action warns and returns the original pull request site. A failed pull request build, invalid site or digest failure stops the step.

A `plain` preview can still have removed pages or changed assets. To skip unchanged deployments, compare the digest with your published build. The digest is the SHA-256 of the `sha256sum` lines for all files sorted by path with `LC_ALL=C`. Paths always start with `site/`, even for a custom output directory.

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

Run both test suites with [uv](https://docs.astral.sh/uv/).

```sh
uv run tests/test_compare.py
uv run tests/test_preview.py
```
