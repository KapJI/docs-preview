# /// script
# requires-python = ">=3.11"
# dependencies = ["lxml==6.1.1"]
# ///
"""Mark what a pull request changes in a Zensical site.

Adds highlights, a "Show changes" switch and a list of the changed pages to the
site in NEW, and writes that list as JSON.
"""

import argparse
import copy
import json
import re
import shutil
from difflib import SequenceMatcher
from pathlib import Path

from lxml import html
from lxml.html.diff import htmldiff_tokens, tokenize

HERE = Path(__file__).parent
ASSETS = "_docs-preview"
ARTICLE = '//article[contains(@class, "md-content__inner")]'
BLOCKS = set(
    "address article aside blockquote center dd details div dl dt fieldset figcaption figure footer form"
    " h1 h2 h3 h4 h5 h6 header hr li main nav ol p pre section summary table tbody td tfoot th thead tr ul".split()
)
# The word diff would mangle these, so each is compared as one piece.
ATOMS = (
    './/*[self::svg or self::script or self::style or self::iframe or self::video or self::audio or self::object'
    ' or self::math or self::input or contains(@class, "arithmatex") or contains(@class, "headerlink")'
    ' or contains(@class, "md-content__button")]'
)
ATOM_URL = "docs-preview:"
RUN = "docs-preview-run"
VOID = ("img", "br", "hr", "input", "wbr")


def to_html(element):
    return html.tostring(element, encoding="unicode", with_tail=False)


def has_class(element, name):
    return name in element.get("class", "").split()


def add_class(element, name):
    element.set("class", f"{element.get('class', '')} {name}".strip())


def replace(old, new):
    new.tail = old.tail
    old.getparent().replace(old, new)


def prepare(article):
    """A copy where each child of a block with blocks inside is a block too."""
    article = copy.deepcopy(article)
    for comment in article.xpath(".//comment()"):
        comment.drop_tree()
    # Here, ins and del mean a change in the pull request.
    for tag, other in (("ins", "u"), ("del", "s")):
        for element in list(article.iter(tag)):
            element.tag = other
    for parent in [article, *article.iterdescendants()]:
        if is_code(parent) or not any(child.tag in BLOCKS for child in parent):
            continue
        children, run = list(parent), None
        pieces = [(None, parent.text)]
        for child in children:
            pieces += [(child, None), (None, child.tail)]
            child.tail = None
            parent.remove(child)
        parent.text = None
        for child, text in pieces:
            if child is not None and child.tag in BLOCKS:
                parent.append(child)
                run = None
            elif child is not None or (text and (run is not None or text.strip())):
                if run is None:
                    run = html.Element("span")
                    run.set("class", RUN)
                    parent.append(run)
                if child is not None:
                    run.append(child)
                elif len(run):
                    run[-1].tail = text
                else:
                    run.text = text
    return article


def is_code(element):
    return element.tag == "pre" or (element.tag == "div" and has_class(element, "highlight"))


def code_of(element):
    # With line numbers, the last code element is the code itself.
    return (element.xpath(".//code") or [element])[-1]


def code_text(element):
    return code_of(element).text_content().rstrip("\n")


def file_name(element):
    return "".join(element.xpath('.//span[@class="filename"]//text()'))


def key(element):
    """Equal for two elements that look the same to a reader."""
    if is_code(element):
        return element.tag, element.get("class"), file_name(element), code_text(element)
    element = copy.deepcopy(element)
    for code in [e for e in element.iterdescendants("div", "pre") if is_code(e)]:
        if code.getparent() is not None:
            text = html.Element("code")
            # Encoded, so that its spaces stay significant.
            text.text = repr(key(code)).encode().hex()
            replace(code, text)
    # A new theme version can change the icon of every button.
    for button in element.xpath('.//a[contains(@class, "md-content__button")]'):
        button.clear(keep_tail=True)
    # Generated ids count the tabs and code blocks before this one.
    text = re.sub(r' (?:id|name|for)="__[^"]*"', "", to_html(element))
    return re.sub(r"\s+", " ", text)


def shell(element):
    return {k: v for k, v in element.attrib.items() if not (k in ("id", "name", "for") and v.startswith("__"))}


def similar(old, new):
    if old.tag != new.tag or has_class(old, RUN) != has_class(new, RUN):
        return 0
    if is_code(new):
        if has_class(new, "mermaid") or file_name(old) != file_name(new):
            return 0
        return SequenceMatcher(None, code_text(old), code_text(new), autojunk=False).ratio()
    if has_class(new, "tabbed-set"):
        labels = './/div[@class="tabbed-labels"]'
        if [key(e) for e in old.xpath(labels)] != [key(e) for e in new.xpath(labels)]:
            return 0
    words = (old.text_content().split(), new.text_content().split())
    return SequenceMatcher(None, *words, autojunk=False).ratio()


def mark_block(element, added):
    if has_class(element, RUN):
        element.tag = "ins" if added else "del"
        del element.attrib["class"]
    else:
        add_class(element, "docs-preview-added" if added else "docs-preview-removed")
    if not added:
        unlink(element)
    return element


def unlink(element):
    """Links and tabs must lead to the new text, not to the removed one."""
    for part in element.iter():
        for name in ("id", "name", "for"):
            part.attrib.pop(name, None)


def pair(old, new):
    """Old and new children in reading order, matched where they are alike."""
    old_keys, new_keys = [key(e) for e in old], [key(e) for e in new]
    for kind, a, b, c, d in SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes():
        if kind == "equal":
            yield from zip(old[a:b], new[c:d], strict=True)
            continue
        for element in new[c:d]:
            scores = [similar(candidate, element) for candidate in old[a:b]]
            best = max(scores, default=0)
            if best < 0.4:
                yield None, element
                continue
            match = a + scores.index(best)
            yield from ((gone, None) for gone in old[a:match])
            yield old[match], element
            a = match + 1
        yield from ((gone, None) for gone in old[a:b])


def mark(old, new):
    """Mark in new, which replaces old, what differs."""
    if key(old) == key(new):
        return
    if is_code(new):
        if code_text(old) == code_text(new):
            add_class(new, "docs-preview-format")
        else:
            mark_lines(old, new)
        return
    if shell(old) != shell(new) and new.tag != "article":
        add_class(new, "docs-preview-format")
    if not any(child.tag in BLOCKS for child in [*old, *new]):
        mark_words(old, new)
        return
    before, after = list(old), list(new)
    if has_class(new, "tabbed-content"):
        pairs = zip(before, after, strict=True)
    else:
        pairs = list(pair(before, after))
    position = 0
    for left, right in pairs:
        if right is None:
            new.insert(position, mark_block(left, added=False))
        elif left is None:
            mark_block(right, added=True)
        else:
            mark(left, right)
        position += 1


class Atoms:
    """Elements swapped for images, which the word diff treats as one piece."""

    def __init__(self):
        self.numbers = {}
        self.taken = {"old": {}, "new": {}}

    def take(self, element, side):
        found = element.xpath(ATOMS)
        for atom in found:
            if any(parent in found for parent in atom.iterancestors()):
                continue
            kind = "button" if has_class(atom, "md-content__button") else key(atom)
            number = self.numbers.setdefault(kind, len(self.numbers))
            self.taken[side].setdefault(number, []).append(atom)
            replace(atom, html.Element("img", src=f"{ATOM_URL}{number}"))

    def put_back(self, element):
        for image in element.xpath(f'.//img[starts-with(@src, "{ATOM_URL}")]'):
            side = "old" if image.xpath("ancestor::del") else "new"
            number = int(image.get("src").removeprefix(ATOM_URL))
            replace(image, copy.deepcopy(self.taken[side][number].pop(0)))


def drop_unbalanced(chunks):
    """Drop tags that open or close only one side of a removal.

    lxml leaves them in, for example when a removal starts in one link and ends
    in the next. The parser would then end the mark too early.
    """
    keep, opened, inside = [True] * len(chunks), [], False
    for number, chunk in enumerate(chunks):
        tag = re.match(r"<(/?)(\w+)", chunk)
        if chunk.strip() == "<del>":
            inside, opened = True, []
        elif chunk.strip() == "</del>":
            inside = False
            for unclosed, _ in opened:
                keep[unclosed] = False
        elif inside and tag and tag[2] not in VOID:
            if not tag[1]:
                opened.append((number, tag[2]))
            elif opened and opened[-1][1] == tag[2]:
                opened.pop()
            else:
                keep[number] = False
    return [chunk for number, chunk in enumerate(chunks) if keep[number]]


def outline(element):
    """The text and tags that are not removed, to prove that nothing got lost."""
    text = "".join(element.xpath(".//text()[not(ancestor::del)]"))
    tags = [
        part.tag
        for part in element.xpath(".//*[not(ancestor-or-self::del or self::ins)]")
        if part.tag in VOID or part.xpath(".//text()[not(ancestor::del)][normalize-space()]")
    ]
    return re.sub(r"\s+", "", text), tags


def mark_words(old, new):
    original, old = copy.deepcopy(new), copy.deepcopy(old)
    addresses = {}
    for link in old.iter("a"):
        addresses.setdefault(link.text_content(), set()).add(link.get("href"))
    atoms = Atoms()
    atoms.take(old, "old")
    atoms.take(new, "new")
    # As lxml's htmldiff(), but it doesn't print link addresses into the text.
    chunks = htmldiff_tokens(*(tokenize(to_html(e), include_hrefs=False) for e in (old, new)))
    result = html.fragment_fromstring("".join(drop_unbalanced(chunks)).strip(), create_parent="div")
    if len(result) == 1 and result[0].tag == new.tag and not (result.text or "").strip():
        result = result[0]
    expected = outline(new)
    if outline(result) != expected:
        # Rare, so show the old and the new text whole.
        atoms.put_back(old)
        for part in list(new):
            new.remove(part)
        new.text = None
        for tag, source in (("del", old), ("ins", original)):
            whole = html.Element(tag)
            whole.text = source.text
            whole.extend(list(source))
            new.append(whole)
    else:
        atoms.put_back(result)
        for part in list(new):
            new.remove(part)
        new.text = result.text
        new.extend(list(result))
    for removed in new.iter("del"):
        unlink(removed)
    for link in new.xpath(".//a[@href][not(ancestor::ins or ancestor::del or .//ins or .//del)]"):
        if link.get("href") not in addresses.get(link.text_content(), {link.get("href")}):
            add_class(link, "docs-preview-link")
            link.set("title", "This link's address changed")
    for change in new.xpath(".//ins | .//del"):
        if not change.text_content().strip() and not change.xpath(".//*[not(self::span)]"):
            change.drop_tag()
    if not new.xpath('.//ins | .//del | .//a[contains(@class, "docs-preview-link")]'):
        add_class(new, "docs-preview-format")


def split_lines(code):
    """The content of code as one span for each line, with its colours."""
    lines, path = [], []

    def add_line():
        lines.append(html.Element("span"))
        # An element that goes on after the line break opens again.
        path[:] = [lines[-1], *(html.Element(part.tag, {"class": part.get("class", "")}) for part in path[1:])]
        for parent, child in zip(path, path[1:]):
            parent.append(child)

    def add_text(text):
        for number, piece in enumerate((text or "").split("\n")):
            if number:
                add_piece("\n")
                add_line()
            add_piece(piece)

    def add_piece(text):
        if len(path[-1]):
            path[-1][-1].tail = (path[-1][-1].tail or "") + text
        else:
            path[-1].text = (path[-1].text or "") + text

    def add_content(element):
        add_text(element.text)
        for child in element:
            part = html.Element(child.tag, dict(child.attrib))
            path[-1].append(part)
            path.append(part)
            add_content(child)
            path.pop()
            add_text(child.tail)

    add_line()
    add_content(code)
    if not lines[-1].text_content():
        lines.pop()
    return lines


def mark_lines(old, new):
    """Mark lines inside new, so that the theme still treats it as its own block."""
    code = code_of(new)
    before, after = code_text(old).split("\n"), code_text(new).split("\n")
    # The theme can be set up to put each line in a span with an id.
    spans = code.xpath("./span[@id]")
    if [span.text_content().rstrip("\n") for span in spans[: len(after)]] != after:
        spans = split_lines(code)
        for part in list(code):
            code.remove(part)
        code.text = None
        code.extend(spans)
    for numbers in new.xpath('.//td[contains(@class, "linenos")]'):
        # The column has no numbers for the removed lines.
        numbers.drop_tree()
    for kind, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        for span in spans[c:d]:
            add_class(span, "docs-preview-added")
        for line in before[a:b]:
            removed = html.Element("del")
            removed.text = line + "\n"
            if c < len(after):
                spans[c].addprevious(removed)
            else:
                code.append(removed)
    add_class(new, "docs-preview-code")


def compare_articles(old, new):
    """The new article with its changes marked, or None if nothing changed."""
    old, new = prepare(old), prepare(new)
    if key(old) == key(new):
        return None
    mark(old, new)
    for run in new.xpath(f'.//span[contains(@class, "{RUN}")]'):
        if has_class(run, "docs-preview-format"):
            run.set("class", "docs-preview-format")
        else:
            run.drop_tag()
    add_class(new, "docs-preview-marked")
    return new


def first(tree, path):
    return None if tree is None else next(iter(tree.xpath(path)), None)


def title_of(tree):
    if tree is None:
        return ""
    heading = first(tree, f"{ARTICLE}//h1")
    if heading is None:
        return (tree.findtext(".//title") or "").strip()
    return "".join(heading.xpath('.//text()[not(ancestor::a[@class="headerlink"])]')).strip()


def address(path):
    return "/" + (path.as_posix().removesuffix("index.html") if path.name == "index.html" else path.as_posix())


def read(path):
    """The page, or None if the file is empty."""
    return html.parse(path, html.HTMLParser(encoding="utf-8")).getroot()


def files_in(site):
    return {path.relative_to(site) for path in site.rglob("*") if path.is_file()}


def compare_sites(old_site, new_site):
    """The summary, and the marked article of each changed page."""
    old_files, new_files = files_in(old_site), files_in(new_site)
    pages, marked = [], {}
    for path in sorted(path for path in new_files if path.suffix == ".html"):
        new = read(new_site / path)
        article = first(new, ARTICLE)
        page = {"url": address(path), "title": title_of(new)}
        if path not in old_files:
            if article is not None:
                pages.append(page | {"status": "added"})
            continue
        old = read(old_site / path)
        old_article = first(old, ARTICLE)
        if old_article is None or article is None:
            # There is nothing to compare, but gaining or losing it is a change.
            if old_article is not article:
                pages.append(page | {"status": "changed"})
            continue
        changes = compare_articles(old_article, article)
        if changes is not None:
            pages.append(page | {"status": "changed"})
            marked[path] = changes
    both = old_files & new_files
    files = (old_files ^ new_files) | {
        path for path in both if (old_site / path).read_bytes() != (new_site / path).read_bytes()
    }
    summary = {
        "pages": pages,
        "removed": [address(path) for path in sorted(old_files - new_files) if path.suffix == ".html"],
        # The search index and the sitemap only follow the pages.
        "files": [
            path.as_posix()
            for path in sorted(files)
            if path.suffix != ".html" and path.name not in ("search.json", "sitemap.xml", "sitemap.xml.gz")
        ],
    }
    return summary, marked


def controls(pages):
    """The switch, the arrows and the list of changed pages for the header."""
    box = html.fragment_fromstring((HERE / "controls.html").read_text(encoding="utf-8"))
    first(box, './/*[@data-part="count"]').text = f"{len(pages)} page{'s' if len(pages) != 1 else ''}"
    items = first(box, './/*[@data-part="pages"]')
    for page in pages:
        link = html.Element("a", href=page["url"])
        link.text = page["title"] or page["url"]
        if page["status"] == "added":
            link.tail = " (new page)"
        item = html.Element("li")
        item.append(link)
        items.append(item)
    return to_html(box)


def article_span(text):
    start = re.search(r'<article\b[^>]*md-content__inner', text).start()
    depth = 0
    for tag in re.finditer(r"<(/?)article\b[^>]*>", text[start:]):
        depth += -1 if tag[1] else 1
        if depth == 0:
            return start, start + tag.end()
    raise ValueError("The article has no end")


def write_page(path, marked, header):
    # Edited as text, so everything outside the article stays as it was built.
    text = path.read_text(encoding="utf-8")
    head = (
        f'<link rel="stylesheet" href="/{ASSETS}/preview.css">'
        f'<script src="/{ASSETS}/preview.js"></script></head>'
    )
    text = text.replace("</head>", head, 1)
    title = re.search(r'<div class="md-header__title".*?</div>\s*</div>\s*</div>', text, re.S)
    if title:
        text = text[: title.end()] + header + text[title.end() :]
    if marked is not None:
        start, end = article_span(text)
        text = (
            f"{text[:start]}{to_html(marked)}"
            f"<template data-docs-preview>{text[start:end]}</template>"
            f"<script>docsPreview.show()</script>{text[end:]}"
        )
    path.write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True, help="site built from the base branch")
    parser.add_argument("--new", type=Path, required=True, help="site to mark, changed in place")
    parser.add_argument("--summary", type=Path, required=True, help="JSON file to write")
    args = parser.parse_args()
    for site in (args.old, args.new):
        if not site.is_dir():
            parser.error(f"{site} is not a folder")
    if (args.new / ASSETS).exists():
        parser.error(f"{args.new} is marked already")
    summary, marked = compare_sites(args.old, args.new)
    args.summary.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not summary["pages"]:
        return
    header = controls(summary["pages"])
    for path in args.new.rglob("*.html"):
        write_page(path, marked.get(path.relative_to(args.new)), header)
    shutil.copytree(HERE / "assets", args.new / ASSETS)


if __name__ == "__main__":
    main()
