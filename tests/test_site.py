"""Checks on the multi-page site and the launcher logic (no browser is opened)."""

import base64
import io
import json
import os
from html.parser import HTMLParser
from pathlib import Path

import pytest

from PIL import Image

from app import images, info_page, launcher, page_builder

SITE = launcher.SITE_DIR
NAV_PAGES = [(p["id"], p["file"]) for p in page_builder.read_pages(SITE)]
EXTRA_FILES = {"builder.html", "info.html"}   # in site/ but not in the page list
HTML_FILES = sorted(p for p in SITE.glob("*.html") if not p.name.startswith("_"))
VOID = {"meta", "link", "br", "img", "input", "hr"}


class TagBalance(HTMLParser):
    """Collect hrefs/srcs and verify every non-void tag is closed in order."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.refs: list[str] = []
        self.errors: list[str] = []
        self.body_page: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "body":
            self.body_page = a.get("data-page")
        for key in ("href", "src"):
            if a.get(key) and not a[key].startswith(("data:", "#", "http")):
                self.refs.append(a[key])
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}> (open: {self.stack[-3:]})")
        else:
            self.stack.pop()


def parse(path: Path) -> TagBalance:
    parser = TagBalance()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def test_page_list_is_numbered_in_order() -> None:
    assert [i for i, _ in NAV_PAGES] == [str(n) for n in range(len(NAV_PAGES))]
    for _, file in NAV_PAGES:
        assert (SITE / file).exists(), file


def test_every_html_file_is_in_nav() -> None:
    assert {p.name for p in HTML_FILES} == {file for _, file in NAV_PAGES} | EXTRA_FILES


@pytest.mark.parametrize("path", HTML_FILES, ids=lambda p: p.name)
def test_page_markup(path: Path) -> None:
    parser = parse(path)
    assert not parser.errors and not parser.stack, (parser.errors, parser.stack)
    if path.name not in EXTRA_FILES:
        assert parser.body_page == dict((f, i) for i, f in NAV_PAGES)[path.name]
    for ref in parser.refs:
        assert (SITE / ref).exists(), f"{path.name} -> {ref}"
    if path.name != "info.html":                 # info page: plain document, closes on any key/click
        assert "css/motivate.css" in parser.refs and "js/nav.js" in parser.refs


def test_stops_links_to_patience() -> None:
    # The BE PATIENT line (moved from Marathon to Stops on 2026-12-20) links to the Patience page.
    stops = next(f for _, f in NAV_PAGES if f.endswith("_stops.html"))
    patience = next(f for _, f in NAV_PAGES if f.endswith("_patience.html"))
    assert f'href="{patience}"' in (SITE / stops).read_text(encoding="utf-8")


def test_load_config_creates_defaults(tmp_path: Path) -> None:
    cfg = tmp_path / "config.json"
    assert launcher.load_config(cfg) == launcher.DEFAULT_CONFIG
    assert json.loads(cfg.read_text(encoding="utf-8")) == launcher.DEFAULT_CONFIG


def test_start_page_falls_back_to_index() -> None:
    assert launcher.start_page_path({"start_page": "05_thinking.html"}).name == "05_thinking.html"
    assert launcher.start_page_path({"start_page": "missing.html"}).name == "index.html"
    assert launcher.start_page_path({"start_page": "../main.py"}).name == "index.html"


# ------------------------------------------------------------ page builder ----

def make_site(tmp_path: Path) -> Path:
    """A small copy of the site: home, 1 Alpha (links to 2), 2 Beta, 3 placeholder."""
    site = tmp_path / "site"
    (site / "js").mkdir(parents=True)
    (site / "js" / "nav.js").write_text(
        (SITE / "js" / "nav.js").read_text(encoding="utf-8"), encoding="utf-8"
    )
    page_builder.write_pages(site, [{"id": "0", "file": "index.html", "label": "Home", "title": "MOTIVATE HOME"}])
    (site / "index.html").write_text('<body data-page="0"></body>', encoding="utf-8")
    page_builder.insert_page(site, page_builder.PageSpec.from_dict(
        {"number": 1, "name": "Alpha", "lines": [{"text": "A"}]}))
    page_builder.insert_page(site, page_builder.PageSpec.from_dict(
        {"number": 2, "name": "Beta", "lines": [{"text": "B"}]}))
    page_builder.add_placeholder(site, 3)
    alpha = site / "01_alpha.html"
    alpha.write_text(alpha.read_text(encoding="utf-8").replace(
        '<div class="line-1">A</div>', '<div class="line-1"><a href="02_beta.html">A</a></div>'), encoding="utf-8")
    return site


def spec(**kw) -> page_builder.PageSpec:
    data = {"number": 2, "name": "New Page", "lines": [{"text": "HELLO <world>"}]} | kw
    return page_builder.PageSpec.from_dict(data)


def test_insert_renumbers_following_pages(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    page_builder.insert_page(site, spec(), tmp_path / "backups")
    pages = page_builder.read_pages(site)
    assert [(p["id"], p["file"], p["title"]) for p in pages] == [
        ("0", "index.html", "MOTIVATE HOME"),
        ("1", "01_alpha.html", "JR1"),
        ("2", "02_new_page.html", "JR2"),
        ("3", "03_beta.html", "JR3"),
        ("4", "04_page_4.html", "JR4"),
    ]
    assert sorted(p.name for p in site.glob("*.html")) == [
        "01_alpha.html", "02_new_page.html", "03_beta.html", "04_page_4.html", "index.html"]
    beta = (site / "03_beta.html").read_text(encoding="utf-8")
    assert 'data-page="3"' in beta and "<title>JR3</title>" in beta
    assert 'href="03_beta.html"' in (site / "01_alpha.html").read_text(encoding="utf-8")
    placeholder = (site / "04_page_4.html").read_text(encoding="utf-8")
    assert ">PAGE 4<" in placeholder and "PAGE 4 - PAGE 4" in placeholder
    new = (site / "02_new_page.html").read_text(encoding="utf-8")
    assert "HELLO &lt;world&gt;" in new and 'data-page="2"' in new
    assert len(list((tmp_path / "backups").glob("site_backup_*.zip"))) == 1


def test_insert_at_end_renames_nothing(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    page_builder.insert_page(site, spec(number=4))
    assert [p["file"] for p in page_builder.read_pages(site)][-1] == "04_new_page.html"
    assert (site / "03_page_3.html").exists()


def test_alignment_and_line_styles() -> None:
    html = page_builder.render_page(spec(
        h_align="Right", h_indent=2, v_align="Top", v_indent=1,
        lines=[{"text": "X", "font": "Times New Roman", "size": 2.5, "font_type": "Bold Italic",
                "color": "#FF0000", "space_after": 1}]), "JR2")
    assert "align-items: flex-end;" in html and "padding-right: calc(5vw + 2rem);" in html
    assert "justify-content: flex-start;" in html and "padding-top: calc(2rem + 1rem);" in html
    assert ("font-size: 2.5rem; font-family: 'Times New Roman', serif; color: #ff0000; "
            "font-weight: bold; font-style: italic; margin-bottom: 1rem;") in html


@pytest.mark.parametrize("bad, message", [
    ({"name": ""}, "name is required"),
    ({"lines": [{"text": ""}]}, "at least one line"),
    ({"lines": [{"text": "x", "color": "red"}]}, "color"),
    ({"lines": [{"text": "x", "font": "Comic Sans"}]}, "font must be"),
    ({"lines": [{"text": "x", "size": 99}]}, "font size"),
    ({"h_align": "Justify"}, "Horizontal alignment"),
])
def test_spec_validation(bad: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        spec(**bad)


@pytest.mark.parametrize("number", range(1, len(NAV_PAGES)))
def test_every_real_page_loads_and_round_trips(number: int) -> None:
    loaded = page_builder.load_page(SITE, number)
    assert loaded.lines and len(loaded.lines) <= page_builder.MAX_LINES
    again = page_builder.PageSpec.from_dict(loaded.to_dict())
    html = page_builder.render_page(again, "T")
    assert page_builder.page_spec_from_html(html, number, loaded.name) == loaded


def test_load_original_page_styles() -> None:
    # Found by name, not number: pages can be reordered in the builder.
    key_number = next(int(p["id"]) for p in page_builder.read_pages(SITE) if p["label"].lower() == "key points")
    key = page_builder.load_page(SITE, key_number)
    first = key.lines[0]
    assert (first.text, first.font, first.size, first.color) == (
        "NO TRADE BEFORE 10:00am EDT", "Arial Black", 4.0, "#083a5e")
    assert key.lines[1].text == "&nbsp;" and key.lines[1].color == "#ffffff"
    assert any(ln.text == "SET & FORGET" for ln in key.lines)
    # The left-aligned "Alignment:" page, found by its content (pages can be reordered).
    left_number = next(int(n) for n, f in NAV_PAGES[1:] if "<strong>Alignment:</strong>" in (SITE / f).read_text(encoding="utf-8"))
    left = page_builder.load_page(SITE, left_number)
    assert left.h_align == "Left" and left.lines[1].text.startswith("<strong>Alignment:</strong>")


@pytest.mark.parametrize("typed, html", [
    ("P&L", "P&amp;L"),
    ("A &nbsp; &bull; B", "A &nbsp; &bull; B"),
    ("<strong>Bold</strong> text<br>next", "<strong>Bold</strong> text<br>next"),
    ("<b>open", "<b>open</b>"),
    ("stray </em> close", "stray  close"),
    ("<script>x</script>", "&lt;script&gt;x&lt;/script&gt;"),
    ('<a href="javascript:x">y</a>', '&lt;a href="javascript:x"&gt;y'),
    ('<a class="text-link" href="13_patience.html">go</a>', '<a class="text-link" href="13_patience.html">go</a>'),
])
def test_clean_text(typed: str, html: str) -> None:
    assert page_builder.clean_text(typed) == html


def test_update_page_rewrites_lines_and_keeps_number(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    loaded = page_builder.load_page(site, 2)
    data = loaded.to_dict()
    data["lines"] = [data["lines"][0] | {"text": "B edited", "color": "#ff0000"}, {"text": "added line"}]
    page_builder.update_page(site, page_builder.PageSpec.from_dict(data), tmp_path / "backups")
    edited = page_builder.load_page(site, 2)
    assert [ln.text for ln in edited.lines] == ["B edited", "added line"]
    assert edited.lines[0].color == "#ff0000"
    text = (site / "02_beta.html").read_text(encoding="utf-8")
    assert 'data-page="2"' in text and "<title>JR2</title>" in text
    assert len(list((tmp_path / "backups").glob("site_backup_*.zip"))) == 1


def test_update_page_rename_moves_file_and_links(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    data = page_builder.load_page(site, 2).to_dict() | {"name": "Gamma"}
    page_builder.update_page(site, page_builder.PageSpec.from_dict(data))
    assert not (site / "02_beta.html").exists() and (site / "02_gamma.html").exists()
    assert page_builder.read_pages(site)[2] == {
        "id": "2", "file": "02_gamma.html", "label": "Gamma", "title": "JR2"}
    assert 'href="02_gamma.html"' in (site / "01_alpha.html").read_text(encoding="utf-8")


def test_update_placeholder_drops_marker(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    data = page_builder.load_page(site, 3).to_dict() | {"lines": [{"text": "Real content"}]}
    page_builder.update_page(site, page_builder.PageSpec.from_dict(data))
    assert page_builder.PLACEHOLDER not in (site / "03_page_3.html").read_text(encoding="utf-8")


def test_update_rejects_unknown_page(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    with pytest.raises(ValueError, match="between 1 and 3"):
        page_builder.update_page(site, spec(number=4))


def test_insert_rejects_out_of_range_number(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    with pytest.raises(ValueError, match="between 1 and 4"):
        page_builder.insert_page(site, spec(number=9))


# ------------------------------------------------------- reorder / delete ----

def test_reorder_renumbers_files_titles_links_and_menu(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    files = [p["file"] for p in page_builder.read_pages(site)[1:]]
    summary = page_builder.reorder_pages(site, [3, 1, 2], [], tmp_path / "backups", files)
    assert summary == "3 page(s) renumbered"
    assert [(p["id"], p["file"], p["label"], p["title"]) for p in page_builder.read_pages(site)] == [
        ("0", "index.html", "Home", "MOTIVATE HOME"),
        ("1", "01_page_1.html", "Page 1", "JR1"),
        ("2", "02_alpha.html", "Alpha", "JR2"),
        ("3", "03_beta.html", "Beta", "JR3"),
    ]
    assert sorted(p.name for p in site.glob("*.html")) == [
        "01_page_1.html", "02_alpha.html", "03_beta.html", "index.html"]
    alpha = (site / "02_alpha.html").read_text(encoding="utf-8")
    assert 'data-page="2"' in alpha and "<title>JR2</title>" in alpha and 'href="03_beta.html"' in alpha
    placeholder = (site / "01_page_1.html").read_text(encoding="utf-8")
    assert 'data-page="1"' in placeholder and ">PAGE 1<" in placeholder and "PAGE 1 - PAGE 1" in placeholder
    assert len(list((tmp_path / "backups").glob("site_backup_*.zip"))) == 1


def test_delete_page_removes_file_and_unlinks_it(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    summary = page_builder.reorder_pages(site, [1, 3], [2])
    assert summary == "1 page(s) renumbered; deleted 2 - Beta"
    assert [p["file"] for p in page_builder.read_pages(site)] == ["index.html", "01_alpha.html", "02_page_2.html"]
    assert not (site / "02_beta.html").exists() and not (site / "03_page_3.html").exists()
    alpha = (site / "01_alpha.html").read_text(encoding="utf-8")
    assert '<div class="line-1">A</div>' in alpha and "02_beta.html" not in alpha
    assert ">PAGE 2<" in (site / "02_page_2.html").read_text(encoding="utf-8")


def test_delete_last_page_renumbers_nothing(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    assert page_builder.reorder_pages(site, [1, 2], [3]) == "deleted 3 - Page 3"
    assert [p["file"] for p in page_builder.read_pages(site)] == ["index.html", "01_alpha.html", "02_beta.html"]


@pytest.mark.parametrize("order, delete, expected, message", [
    ([1, 2, 3], [], None, "did not change"),
    ([1, 2], [], None, "exactly once"),
    ([1, 2, 2], [3], None, "exactly once"),
    ([], [1, 2, 3], None, "At least one page"),
    (["x", 2, 3], [], None, "whole numbers"),
    ([3, 2, 1], [], ["01_alpha.html", "02_beta.html"], "changed since"),
])
def test_reorder_validation(tmp_path: Path, order: list, delete: list, expected: list | None, message: str) -> None:
    site = make_site(tmp_path)
    with pytest.raises(ValueError, match=message):
        page_builder.reorder_pages(site, order, delete, tmp_path / "backups", expected)
    assert not (tmp_path / "backups").exists()            # nothing backed up, nothing changed
    assert (site / "02_beta.html").exists()


# ------------------------------------------------------------ image lines ----

def image_line(**kw) -> dict:
    return {"kind": "image", "layout": "Horizontal", "space_after": 1,
            "images": [{"src": "img/chart.jpg", "width": 12, "link": "02_beta.html"},
                       {"src": "img/photo.png", "width": 8.5}]} | kw


def test_image_line_renders_and_round_trips() -> None:
    page = spec(lines=[{"text": "TOP"}, image_line(), image_line(layout="Vertical", images=[{"src": "img/a.gif"}])],
                h_align="Left")
    html = page_builder.render_page(page, "JR2")
    assert '<div class="line-2 img-line horizontal">' in html
    assert '<a class="img-link" href="02_beta.html"><img src="img/chart.jpg" alt="" style="width: 12rem;"></a>' in html
    assert '<img src="img/photo.png" alt="" style="width: 8.5rem;">' in html
    assert ".page .line-3 { margin-bottom: 1rem; align-items: flex-start; }" in html
    assert page_builder.page_spec_from_html(html, 2, "New Page") == page


@pytest.mark.parametrize("line, message", [
    (image_line(images=[{"src": "img/x.jpg"}] * 5), "4 pictures max"),
    (image_line(images=[{"src": "../secret.jpg"}]), "missing"),
    (image_line(images=[{"src": "img/x.jpg", "link": "javascript:x"}]), "link must be a page"),
    (image_line(images=[{"src": "img/x.jpg", "width": 500}]), "width"),
    (image_line(layout="Grid"), "layout"),
    (image_line(images=[]), "at least one line"),
])
def test_image_line_validation(line: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        spec(lines=[line])


def test_insert_updates_image_links_of_the_new_page(tmp_path: Path) -> None:
    site = make_site(tmp_path)
    page_builder.insert_page(site, spec(number=1, lines=[image_line()]))
    assert 'href="03_beta.html"' in (site / "01_new_page.html").read_text(encoding="utf-8")


def picture(fmt: str = "JPEG", size: tuple[int, int] = (3000, 1500)) -> str:
    """A picture as a data URL; JPEGs carry EXIF metadata (camera make)."""
    img = Image.new("RGB", size, (0, 112, 192))
    out = io.BytesIO()
    if fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010F] = "Phone camera"
        img.save(out, fmt, exif=exif)
    else:
        img.save(out, fmt)
    return "data:image/x;base64," + base64.b64encode(out.getvalue()).decode()


def test_image_upload_shrinks_strips_and_reuses(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    saved = images.save_upload(site, "My Chart (1).JPG", picture())
    assert saved == {"src": "img/my_chart_1.jpg", "width": 1920, "height": 960}
    with Image.open(site / saved["src"]) as img:
        assert not img.getexif()
    assert images.save_upload(site, "My Chart (1).JPG", picture())["src"] == "img/my_chart_1.jpg"
    other = images.save_upload(site, "My Chart (1).png", picture("PNG", (50, 40)))
    assert other["src"] == "img/my_chart_1.png"
    different = images.save_upload(site, "my chart 1.jpg", picture(size=(100, 100)))
    assert different["src"] == "img/my_chart_1_2.jpg"


@pytest.mark.parametrize("data, message", [
    ("data:text/plain;base64,aGVsbG8=", "not a picture"),
    ("not base64 !!", "could not be read"),
    ("", "empty"),
])
def test_image_upload_rejects_bad_files(tmp_path: Path, data: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        images.save_upload(tmp_path, "x.jpg", data)


# ------------------------------------------------------------ info page ----

INFO_DOCX = launcher.PROJECT_DIR / "assets" / info_page.DOCX_NAME


def test_info_page_matches_docx() -> None:
    """site/info.html is the current build of the Word master copy."""
    body = info_page.docx_to_html(INFO_DOCX)
    page = (SITE / info_page.PAGE_NAME).read_text(encoding="utf-8")
    assert body in page and info_page.BODY_MARK not in page


def test_info_docx_mapping() -> None:
    body = info_page.docx_to_html(INFO_DOCX)
    assert body.count("<h1>") == 1 and "<h2>PURPOSE</h2>" in body and "<h3>Modes</h3>" in body
    assert "<li><strong>&lt;br&gt;</strong> starts a new line" in body      # typed tags stay text
    assert "<ul>" in body and body.count("<ul>") == body.count("</ul>")


def test_info_refresh_only_when_docx_is_newer(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "site").mkdir()
    docx = tmp_path / "assets" / info_page.DOCX_NAME
    docx.write_bytes(INFO_DOCX.read_bytes())
    assert info_page.refresh(tmp_path) is True
    assert info_page.refresh(tmp_path) is False
    later = (tmp_path / "site" / info_page.PAGE_NAME).stat().st_mtime + 10
    os.utime(docx, (later, later))
    assert info_page.refresh(tmp_path) is True
