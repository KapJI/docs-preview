# Docs preview

GitHub Actions for previews of documentation sites built with [Zensical](https://zensical.org/).

![The cgt-calc.uk preview lists two changed pages and shows new wording in green beside the old wording struck through in red.](docs/compare.png)

## Compare

`KapJI/docs-preview/compare` marks what a pull request changes in the built site:

- added text is green, removed text is red, and a link with a new address or text with new formatting has a dashed outline
- a switch in the header hides the changes and shows the page as it will be published
- arrows lead to the previous and next change
- a list in the header links to every changed or new page

It compares the main content of each page. A changed style or menu is not marked, and neither is an image replaced under the same file name. Changed images and styles are listed in the JSON file.

Build the site twice, from the base branch and from the pull request, and run the action before you upload the result. [Install uv](https://github.com/astral-sh/setup-uv) first. The action needs no secrets, so run it in the `pull_request` workflow.

```yaml
- uses: KapJI/docs-preview/compare@COMMIT
  with:
    old: site-base
    new: site
    summary: changes.json
```

Replace `COMMIT` with a full commit SHA. The action changes the `new` folder, so use it for previews only. The site must be served from the root of its domain.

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

Run the tests with `uv run tests/test_compare.py`.
