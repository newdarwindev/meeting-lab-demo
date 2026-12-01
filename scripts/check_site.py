#!/usr/bin/env python3
"""Check static paths, anchors, accessibility basics and the public signup boundary."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import re

ROOT = Path(__file__).resolve().parents[1]
html = (ROOT / "index.html").read_text()
css = (ROOT / "styles.css").read_text()
business_html = (ROOT / "business.html").read_text()
business_css = (ROOT / "business.css").read_text()


class Document(HTMLParser):
    def __init__(self, *, public_evidence=False):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.anchor_refs = []
        self.cross_refs = []
        self.attrs = []
        self.files = set()
        self.art = []
        self.external_count = 0
        self.public_evidence = public_evidence
        self.signup_count = 0
        self.scripts = []
        self.headings = {"h1": 0, "h2": 0}
        self.stack = []

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}:
            self.stack.append((tag, attrs))
        assert tag not in {"form", "iframe"}, f"Unexpected active element: {tag}"
        if tag == "script":
            assert attrs == {"src": "experiment.js", "defer": None}, attrs
            self.scripts.append(attrs["src"])
        if tag == "html":
            assert attrs.get("lang") == "en"
        if tag == "main":
            assert attrs.get("id") == "main"
        if tag in self.headings:
            self.headings[tag] += 1
        if "id" in attrs:
            assert attrs["id"] not in self.ids, f'Duplicate id {attrs["id"]}'
            self.ids.add(attrs["id"])
        if "aria-labelledby" in attrs:
            self.anchor_refs += attrs["aria-labelledby"].split()
        if "data-waitlist" in attrs:
            self.signup_count += 1
        for prop in ("href", "src"):
            if prop not in attrs:
                continue
            value = attrs[prop]
            parts = urlsplit(value)
            if (parts.scheme or parts.netloc) and not (tag == "a" and value == "https://github.com/newdarwindev/meeting-lab-demo"):
                assert tag == "a" and parts.scheme == "https" and (
                    any("data-waitlist" in a for _, a in self.stack)
                    or self.public_evidence and parts.hostname in {
                        "github.com", "newdarwindev.github.io"
                    }
                )
                assert parts.username is None and parts.password is None
                self.external_count += 1
            if parts.fragment and not parts.path and not parts.netloc:
                self.anchor_refs.append(parts.fragment)
            if parts.path and not parts.scheme and not parts.netloc:
                assert not parts.path.startswith("/") and ".." not in Path(parts.path).parts
                assert (ROOT / parts.path).is_file(), f"Missing asset {parts.path}"
                self.files.add(parts.path)
                if parts.path.endswith(".html"):
                    self.cross_refs.append((parts.path, parts.fragment))
        if tag == "img":
            assert "alt" in attrs and attrs.get("width") and attrs.get("height")
            if attrs["src"].endswith(".webp"):
                assert attrs["alt"].strip() and (attrs["width"], attrs["height"]) == ("1400", "788")
                data = (ROOT / attrs["src"]).read_bytes()
                assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                self.art.append(attrs["src"])

    def handle_endtag(self, tag):
        actual, _ = self.stack.pop()
        assert tag == actual, f"Incorrect nesting: expected </{actual}>, got </{tag}>"


page = Document()
page.feed(html)
page.close()
assert not page.stack
assert page.headings["h1"] == 1 and page.headings["h2"] >= 5
assert set(page.anchor_refs) <= page.ids, set(page.anchor_refs) - page.ids
assert len(set(page.art)) == len(page.art) == 5
assert len(re.findall(r"CONCEPT 0[1-5] / 05", html)) == 5
assert page.signup_count == 1 and page.external_count <= 1
assert page.scripts == ["experiment.js"] and "aggregate" in html
for state in ("Fresh", "Stale", "Missing"):
    assert html.count(f"<summary>{state}</summary>") == 1, state
assert html.count('name="teach-back"') == 3
assert "has no event timestamp" in html and "before the rehearsal" in html

assert html.count('class="monitor-bar"') == 5
assert "STATUS: CONCEPT" in html and "Unproven:" in html
assert page.external_count == 1 or "SIGNUP: NOT OPEN YET" in html
assert "styles.css" in page.files and "assets/lab.svg" in page.files
assert "@media(max-width:600px)" in css and "prefers-reduced-motion" in css and "focus-visible" in css
assert "@keyframes boot-in" in css and "@keyframes cursor-step" in css
assert ".boot,.cursor{animation:none}" in css
assert re.search(r"steps\(1,end\) 3\b", css) and " infinite" not in css

def luminance(hexcode):
    channels = [int(hexcode[i:i+2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return sum(c * w for c, w in zip(linear, (.2126, .7152, .0722)))

for ink in ("--ink", "--full", "--dim", "--green", "--amber"):
    fg = re.search(ink + r":#([a-f0-9]{6})", css).group(1)
    for bg in ("0a0d09", "101610", "1b2816", "182318"):
        assert (luminance(fg) + .05) / (luminance(bg) + .05) >= 4.5, (ink, bg)
assert html.count("github.com/newdarwindev") == 1 and not re.search(r"\b(?:10|172|192)\.\d+\.\d+\.\d+\b", html)
assert (ROOT / ".nojekyll").exists()
business = Document()
business.feed(business_html)
business.close()
assert not business.stack
assert business.headings == {"h1": 1, "h2": 4}
assert set(business.anchor_refs) <= business.ids
assert set(business.art) <= set(page.art) and business.art
assert business.external_count == 0 and business.signup_count == 1
assert business.scripts == page.scripts and "aggregate" in business_html
assert "business.css" in business.files and "styles.css" not in business.files
assert "github.com" not in business_html and "https://" not in business_html
assert business_html.count("<dt>Bring</dt>") == 4
assert business_html.count("<dt>Ask</dt>") == 4
assert business_html.count("<dt>Accept when</dt>") == 4
drilldown = Document(public_evidence=True)
drilldown_html = (ROOT / "drill-down.html").read_text()
drilldown.feed(drilldown_html)
drilldown.close()
assert not drilldown.stack and drilldown.headings == {"h1": 1, "h2": 4}
assert set(drilldown.anchor_refs) <= drilldown.ids
assert not drilldown.scripts and drilldown.signup_count == 0
assert "assets/teach-proof.svg" in drilldown.files and "drill-down.css" in drilldown.files
assert drilldown.external_count == 1  # The public site repository is explicitly exempt.
assert "newdarwin-investors/evidence.html#meeting-lab" in drilldown_html
for document_html in (html, business_html, drilldown_html):
    assert "github.com/newdarwindev/meeting-camera-lab" not in document_html
assert "Exact-revision lab qualification is still pending." in drilldown_html
assert "Not qualified live" in business_html
assert "Planned use case: interview rehearsal." in business_html
routes = {"index.html": page, "business.html": business, "drill-down.html": drilldown}
assert ("drill-down.html", "") in page.cross_refs and ("drill-down.html", "") in business.cross_refs
for document in routes.values():
    for dest, fragment in document.cross_refs:
        assert dest in routes and (not fragment or fragment in routes[dest].ids), (dest, fragment)
assert page.cross_refs.count(("business.html", "")) >= 2
assert business.cross_refs.count(("index.html", "")) >= 2
assert ("index.html", "teach-back-title") in business.cross_refs
assert "early-access" in business.ids
assert 'data-variant-switch href="business.html"' in html
assert 'data-variant-switch href="index.html?view=terminal' in business_html
assert "prefers-reduced-motion" in business_css and "focus-visible" in business_css
for ink in ("--ink", "--muted", "--accent"):
    fg = re.search(ink + r":#([a-f0-9]{6})", business_css).group(1)
    for bg in ("ffffff", "f9fbff", "edf2fa"):
        assert (luminance(bg) + .05) / (luminance(fg) + .05) >= 4.5, (ink, bg)
print("PASS: business page includes 4 decision workflows, relative cross-page navigation, relative demo links, local early access, readable palette, and no third-party assets.")
print(f"PASS: HTML nesting, {len(page.anchor_refs)} fragment references, {len(page.art)} WebP images, text-palette contrast, timed boot and reduced-motion rules, {page.external_count} public signup link(s), no embedded client-side form.")
