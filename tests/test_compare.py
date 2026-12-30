# /// script
# requires-python = ">=3.11"
# dependencies = ["lxml==6.1.1", "pytest==9.0.2"]
# ///
"""Run with: uv run tests/test_compare.py"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from lxml import html

SCRIPT = Path(__file__).parents[1] / "compare/compare.py"
PAGE = """<!doctype html>
<html><head><title>Site</title></head><body>
<header><nav class="md-header__inner"><div class="md-header__title"><div class="md-header__ellipsis">
<div class="md-header__topic"><span>Site</span></div><div class="md-header__topic"><span>Page</span></div>
</div></div></nav></header>
<article class="md-content__inner md-typeset">{}</article></body></html>
"""


def code(text, block=0):
    lines = "".join(
        f'<span id="__span-{block}-{n}"><a id="__codelineno-{block}-{n}" href="#__codelineno-{block}-{n}"></a>{line}\n</span>'
        for n, line in enumerate(text.split("\n"), 1)
    )
    return f'<div class="language-shell highlight"><pre><span></span><code>{lines}</code></pre></div>'


def run(tmp_path, old, new):
    for name, pages in (("old", old), ("new", new)):
        for path, body in pages.items():
            file = tmp_path / name / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(PAGE.format(body) if path.endswith(".html") else body, encoding="utf-8")
    summary = tmp_path / "changes.json"
    subprocess.run(
        [sys.executable, SCRIPT, "--old", tmp_path / "old", "--new", tmp_path / "new", "--summary", summary],
        check=True,
    )
    return json.loads(summary.read_text(encoding="utf-8"))


def marked(tmp_path, old, new):
    run(tmp_path, {"index.html": old}, {"index.html": new})
    text = (tmp_path / "new/index.html").read_text(encoding="utf-8")
    return text[text.index("<article") : text.index("<template data-docs-preview>")]


def plain(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text)).strip()


def lines(text):
    """Each line of the code block with how it is marked."""
    return [
        ("added" if "docs-preview-added" in line.get("class", "") else line.tag, line.text_content())
        for line in html.fromstring(text).xpath("//code/*")
    ]


def test_lists_changed_added_and_removed_pages(tmp_path):
    same = "<h1>Same</h1><p>Text</p>"
    summary = run(
        tmp_path,
        {"index.html": same, "a/index.html": "<h1>A</h1><p>one</p>", "gone/index.html": same, "s.css": "a"},
        {"index.html": same, "a/index.html": "<h1>A</h1><p>two</p>", "b/index.html": "<h1>B</h1>", "s.css": "b"},
    )
    assert summary == {
        "pages": [
            {"url": "/a/", "title": "A", "status": "changed"},
            {"url": "/b/", "title": "B", "status": "added"},
        ],
        "removed": ["/gone/"],
        "files": ["s.css"],
    }
    for page in ("index.html", "a/index.html", "b/index.html"):
        text = (tmp_path / "new" / page).read_text(encoding="utf-8")
        assert text.count("data-docs-preview-controls") == 1
        assert '<a href="/a/">A</a>' in text
        assert text.count("<template data-docs-preview>") == (page == "a/index.html")


def test_leaves_an_unchanged_site_alone(tmp_path):
    page = "<h1>Same</h1>"
    assert run(tmp_path, {"index.html": page}, {"index.html": page})["pages"] == []
    assert (tmp_path / "new/index.html").read_text(encoding="utf-8") == PAGE.format(page)
    assert not (tmp_path / "new/_docs-preview").exists()


def test_marks_words_and_keeps_the_original(tmp_path):
    result = marked(tmp_path, "<p>Export the old file to one folder.</p>", "<p>Export the new file to one folder.</p>")
    assert re.search(r"<del>old\s*</del>", result)
    assert re.search(r"<ins>new\s*</ins>", result)
    page = (tmp_path / "new/index.html").read_text(encoding="utf-8")
    assert "<p>Export the new file to one folder.</p></article></template>" in page


def test_marks_changed_lines_of_a_code_block(tmp_path):
    result = marked(
        tmp_path,
        "<p>Run:</p>" + code("uv sync\nuv run old --flag  x\nls"),
        "<p>Run:</p>" + code("uv sync\nuv run new --flag  x\nls"),
    )
    assert lines(result) == [
        ("span", "uv sync\n"),
        ("del", "uv run old --flag  x\n"),
        ("added", "uv run new --flag  x\n"),
        ("span", "ls\n"),
    ]


def test_marks_a_changed_indent(tmp_path):
    result = marked(tmp_path, code("if x:\n    y"), code("if x:\n        y"))
    assert lines(result) == [("span", "if x:\n"), ("del", "    y\n"), ("added", "        y\n")]


def test_keeps_the_name_of_a_page_that_ends_in_index(tmp_path):
    summary = run(
        tmp_path,
        {"myindex.html": "<p>one</p>", "a.html": "<p>text</p>"},
        {"myindex.html": "<p>two</p>", "a.html": "<p>text</p>"},
    )
    assert [page["url"] for page in summary["pages"]] == ["/myindex.html"]


def test_accepts_an_empty_file(tmp_path):
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "empty.html").touch()
        (tmp_path / name / "emptied.html").write_text(PAGE.format("<p>x</p>") if name == "old" else "")
    summary = run(tmp_path, {}, {})
    assert summary["pages"] == [{"url": "/emptied.html", "title": "", "status": "changed"}]


def test_ignores_code_that_only_moved_down(tmp_path):
    old = f"<h2>Setup</h2>{code('uv sync', 0)}"
    new = f"<h2>First</h2>{code('ls', 0)}<h2>Setup</h2>{code('uv sync', 1)}"
    result = marked(tmp_path, old, new)
    assert "uv sync" not in "".join(re.findall(r"<(?:ins|del)>.*?</(?:ins|del)>", result, re.S))


def test_marks_a_changed_link_address(tmp_path):
    result = marked(
        tmp_path, '<p>See <a href="/old/">the guide</a>.</p>', '<p>See <a href="/new/">the guide</a>.</p>'
    )
    assert 'class="docs-preview-link"' in result and 'href="/new/"' in result
    assert plain(result) == "See the guide."


def test_marks_all_of_a_removal_that_spans_two_items(tmp_path):
    result = marked(
        tmp_path,
        "<ul><li><b>API</b>: rates for 2021 onwards</li><li><a href='/x/'><b>Legacy</b></a>: rates for May 2016. "
        "Nothing earlier: rates for April 2002 come with it</li><li>FIGI</li></ul>",
        "<ul><li><b>API</b>: rates for 2021 onwards. Nothing earlier: rates for April 2002 come with it</li>"
        "<li>FIGI</li></ul>",
    )
    removed = 'ancestor::del or ancestor::*[contains(@class, "docs-preview-removed")]'
    kept = "".join(html.fromstring(result).xpath(f".//text()[not({removed})]"))
    assert kept.replace(" ", "") == "API:ratesfor2021onwards.Nothingearlier:ratesforApril2002comewithitFIGI"
    assert "Legacy" in result


def test_keeps_heading_ids_unique(tmp_path):
    heading = '<h2 id="{0}">{1}<a class="headerlink" href="#{0}">&para;</a></h2><p>Text</p>'
    result = marked(tmp_path, heading.format("setup", "Set up"), heading.format("setup", "Prepare the tool"))
    assert result.count('id="setup"') == 1


def tabs(number, *texts):
    ids = range(1, len(texts) + 1)
    inputs = "".join(f'<input id="__tabbed_{number}_{n}" name="__tabbed_{number}" type="radio">' for n in ids)
    labels = "".join(f'<label for="__tabbed_{number}_{n}">Tab {n}</label>' for n in ids)
    blocks = "".join(f'<div class="tabbed-block">{text}</div>' for text in texts)
    return (
        f'<div class="tabbed-set tabbed-alternate">{inputs}<div class="tabbed-labels">{labels}</div>'
        f'<div class="tabbed-content">{blocks}</div></div>'
    )


def test_keeps_unchanged_tabs_and_cards_in_place(tmp_path):
    result = marked(
        tmp_path,
        tabs(1, code("pip install a"), "<p>Same words.</p>"),
        tabs(1, code("pip install b"), "<p>Same words.</p>"),
    )
    assert '<div class="tabbed-block"><p>Same words.</p></div>' in result
    assert result.count("tabbed-content") == 1


def test_gives_a_removed_tab_set_no_ids(tmp_path):
    result = marked(tmp_path, tabs(1, "<p>Gone</p>") + tabs(2, "<p>a</p>", "<p>b</p>"), tabs(1, "<p>a</p>", "<p>b</p>"))
    assert result.count('id="__tabbed_1_1"') == 1
    assert "docs-preview-removed" in result


def test_drops_comments(tmp_path):
    assert "comment" not in marked(tmp_path, "<!-- comment --><p>a one b</p>", "<!-- comment --><p>a two b</p>")


@pytest.mark.parametrize(
    ("old", "new", "mark"),
    [
        ("<p>Some bold text</p>", "<p>Some <b>bold</b> text</p>", "docs-preview-format"),
        ('<div class="admonition note"><p>Hi</p></div>', '<div class="admonition tip"><p>Hi</p></div>', "format"),
        ("<h2>Set up</h2>", "<h3>Set up</h3>", "docs-preview-added"),
        ("<p>a</p><p>b</p>", "<p>a</p><hr><p>b</p>", "docs-preview-added"),
        (
            '<p><a href="/a/">Setup</a> and <a href="/b/">Usage</a></p>',
            '<p><a href="/b/">Setup</a> and <a href="/b/">Usage</a></p>',
            "docs-preview-link",
        ),
    ],
)
def test_marks_changes_without_new_words(tmp_path, old, new, mark):
    assert mark in marked(tmp_path, old, new)


def test_marks_a_new_code_block_as_new(tmp_path):
    result = marked(tmp_path, code("docker run a"), code("docker run a -v") + code("podman run b", 1))
    assert result.count("<del>docker run a") == 1
    assert result.count("highlight docs-preview-added") == 1


def test_keeps_the_file_name_of_a_code_block(tmp_path):
    block = '<div class="highlight"><span class="filename">x.py</span><pre><code>a = {}\nb = 2\n</code></pre></div>'
    result = marked(tmp_path, block.format(1), block.format(3))
    assert '<span class="filename">x.py</span>' in result
    assert lines(result) == [("del", "a = 1\n"), ("added", "a = 3\n"), ("span", "b = 2\n")]


def test_keeps_the_markup_that_the_copy_button_uses(tmp_path):
    block = (
        '<div data-copy="echo custom"><div class="language-python no-copy annotate highlight"><pre><code>'
        '<span id="__span-0-1">print({}) <span class="c1"># (1)!</span>\n</span></code></pre></div></div>'
    )
    result = marked(tmp_path, block.format(1), block.format(2))
    assert result.count("data-copy") == 1
    assert 'class="language-python no-copy annotate highlight docs-preview-code"' in result
    assert '<span class="c1"># (1)!</span>' in result


@pytest.mark.parametrize("line", ['<span id="line-0-{}">{}\n</span>', "{1}\n"])
def test_keeps_the_colours_for_any_line_span_setting(tmp_path, line):
    def block(value):
        body = line.format(1, f'<b class="n">a</b> = {value} <b class="c1"># (1)!</b>') + line.format(2, "b")
        return f'<div class="highlight"><pre><code>{body}</code></pre></div>'

    result = marked(tmp_path, block(1), block(2))
    assert lines(result) == [("del", "a = 1 # (1)!\n"), ("added", "a = 2 # (1)!\n"), ("span", "b\n")]
    assert '<b class="n">a</b> = 2 <b class="c1"># (1)!</b>' in result


def test_keeps_the_colour_of_text_over_several_lines(tmp_path):
    block = '<div class="highlight"><pre><code><b class="s">"""one\n{}\nend"""</b>\nb\n</code></pre></div>'
    result = marked(tmp_path, block.format("old"), block.format("new"))
    assert lines(result) == [
        ("span", '"""one\n'),
        ("del", "old\n"),
        ("added", "new\n"),
        ("span", 'end"""\n'),
        ("span", "b\n"),
    ]
    assert '<b class="s">new\n</b>' in result


def test_marks_lines_added_or_removed_at_the_end_of_a_block(tmp_path):
    assert lines(marked(tmp_path / "a", code("a\nb"), code("a\nb\nc")))[2:] == [("added", "c\n")]
    assert lines(marked(tmp_path / "b", code("a\nb\nc"), code("a\nb")))[2:] == [("del", "c\n")]


def test_marks_only_the_new_column_of_a_table(tmp_path):
    result = marked(
        tmp_path,
        "<table><tbody><tr><td>Name one</td><td>Size</td></tr></tbody></table>",
        "<table><tbody><tr><td>Name one</td><td>New</td><td>Size</td></tr></tbody></table>",
    )
    assert '<td>Name one</td><td class="docs-preview-added">New</td><td>Size</td>' in result


def test_replaces_the_whole_article(tmp_path):
    marked(tmp_path, "<article>Inner</article><p>a one b</p>", "<article>Inner</article><p>a two b</p>")
    page = (tmp_path / "new/index.html").read_text(encoding="utf-8")
    assert "<article>Inner</article><p>a two b</p></article></template>" in page


def test_refuses_a_missing_folder(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run(
            [sys.executable, SCRIPT, "--old", tmp_path / "typo", "--new", tmp_path, "--summary", tmp_path / "c.json"],
            check=True,
        )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
