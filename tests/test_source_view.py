"""Loading and rendering one source or artifact for the browser and the cockpit pane (goal 30306836)."""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core import source_view as sv


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, source_type TEXT, description TEXT, "
        "mime_type TEXT, canonical_path TEXT, visibility TEXT, cortex_uuid TEXT)"
    )
    c.execute("CREATE TABLE project_findings (id TEXT, finding TEXT, impact REAL, visibility TEXT, finding_data TEXT)")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n\n<script>alert(1)</script> body\n")
    (tmp_path / "pic.png").write_bytes(b"\x89PNG\r\n")
    c.execute(
        "INSERT INTO epistemic_sources VALUES ('s-md', 'Guide', 'guide.md', 'document', 'how to', NULL, NULL, 'local', NULL)"
    )
    c.execute(
        "INSERT INTO epistemic_sources VALUES ('s-img', 'Pic', 'pic.png', 'design', NULL, 'image/png', NULL, 'local', NULL)"
    )
    c.execute(
        "INSERT INTO epistemic_sources VALUES ('s-web', 'Post', 'https://example.com/a', 'web', NULL, NULL, NULL, 'shared', NULL)"
    )
    c.execute("INSERT INTO project_findings VALUES ('f-1', 'Caching <b>halves</b> the latency', 0.7, 'local', '{}')")
    return c


def test_a_markdown_source_loads_its_text_from_the_docs_folder(conn, tmp_path):
    view = sv.load(conn, {"kind": "source", "id": "s-md"}, str(tmp_path))
    assert view["display"] == "markdown" and "# Guide" in view["text"] and view["path"].endswith("docs/guide.md")


def test_an_image_source_keeps_its_path_and_no_text(conn, tmp_path):
    view = sv.load(conn, {"kind": "source", "id": "s-img"}, str(tmp_path))
    assert view["display"] == "image" and view["path"].endswith("pic.png") and not view.get("text")


def test_a_web_source_is_a_link(conn, tmp_path):
    view = sv.load(conn, {"kind": "source", "id": "s-web"}, str(tmp_path))
    assert view["display"] == "url" and view["url"] == "https://example.com/a"


def test_a_finding_loads_as_text_with_its_fields(conn, tmp_path):
    view = sv.load(conn, {"kind": "artifact", "id": "f-1"}, str(tmp_path))
    assert view["display"] == "text" and view["type"] == "finding" and "halves" in view["title"]
    assert "impact: 0.7" in view["text"]


def test_a_path_outside_the_practice_is_not_read(conn, tmp_path):
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s-out', 'x', '../../etc/passwd', 'document', NULL, 'text/plain', NULL, 'local', NULL)"
    )
    view = sv.load(conn, {"kind": "source", "id": "s-out"}, str(tmp_path))
    assert not view.get("text") and not view.get("path")


def test_the_html_escapes_content_and_embeds_by_class(conn, tmp_path):
    md = sv.render_html(sv.load(conn, {"kind": "source", "id": "s-md"}, str(tmp_path)))
    assert "<script>alert(1)</script>" not in md and "&lt;script&gt;" in md
    img = sv.render_html(sv.load(conn, {"kind": "source", "id": "s-img"}, str(tmp_path)))
    assert "<img" in img and "data:image/png;base64," in img  # embedded, no link into hidden folders
    finding = sv.render_html(sv.load(conn, {"kind": "artifact", "id": "f-1"}, str(tmp_path)))
    assert "<b>halves</b>" not in finding


def test_the_terminal_rendering_is_plain_text(conn, tmp_path):
    out = sv.render_terminal(sv.load(conn, {"kind": "source", "id": "s-web"}, str(tmp_path)))
    assert "https://example.com/a" in out and "Post" in out


def test_terminal_output_carries_no_control_sequences(conn, tmp_path):
    """Sweep 2: a title or file text with escape sequences (OSC 52 writes the clipboard) was printed raw into the pane."""
    view = {"title": "x\x1b]52;c;ZXZpbA==\x07y", "type": "t", "display": "text", "visibility": "local", "id": "i",
            "text": "line\x1b[2Jone\nline two\ttab"}  # fmt: skip
    out = sv.render_terminal(view)
    assert "\x1b" not in out and "\x07" not in out and "line two\ttab" in out


def test_an_artifact_view_lists_the_sources_it_cites(conn, tmp_path):
    """Goal 81430ee4: an artifact that cites a source (sourced_from) offers it, so it can be opened from there."""
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT)")
    conn.execute("INSERT INTO artifact_edges VALUES ('f-1', 's-md', 'sourced_from')")
    conn.execute("INSERT INTO artifact_edges VALUES ('f-1', 's-web', 'related')")
    view = sv.load(conn, {"kind": "artifact", "id": "f-1"}, str(tmp_path))
    assert view["cites"] == [{"id": "s-md", "title": "Guide"}]
    assert "cites: Guide (s-md" in sv.render_terminal(view) and "Guide" in sv.render_html(view)


# --- the browser page: readable by snap browsers, markdown formatted (goals 4e1595b2, c2e98118) ----------------------


def test_markdown_renders_formatted_and_raw_html_stays_inert(conn, tmp_path):
    page = sv.render_html(sv.load(conn, {"kind": "source", "id": "s-md"}, str(tmp_path)))
    assert "<h1>Guide</h1>" in page  # rendered, not <pre>
    assert "<script>alert(1)</script>" not in page  # raw html in markdown is escaped


def test_an_image_is_embedded_not_linked_into_a_hidden_folder(conn, tmp_path):
    page = sv.render_html(sv.load(conn, {"kind": "source", "id": "s-img"}, str(tmp_path)))
    assert "data:image/png;base64," in page and "file://" not in page


# --- why a file is not shown; file:// addresses (pass-2 audit #4, #5) ----------------------------------------------------


def test_a_file_url_inside_the_practice_resolves(conn, tmp_path):
    url = (tmp_path / "docs" / "guide.md").as_uri()
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s-fu', 'G', ?, 'document', NULL, NULL, NULL, 'local', NULL)", (url,)
    )
    view = sv.load(conn, {"kind": "source", "id": "s-fu"}, str(tmp_path))
    assert view.get("path", "").endswith("docs/guide.md") and "# Guide" in view["text"]


@pytest.mark.parametrize(
    "stored, reason",
    [("gone.md", "deleted"), ("/etc/hostname", "outside_practice"), ("", "no_path")],
)
def test_a_source_that_cannot_be_shown_says_why(conn, tmp_path, stored, reason):
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s-x', 'X', ?, 'document', NULL, 'text/plain', NULL, 'local', NULL)",
        (stored,),
    )
    view = sv.load(conn, {"kind": "source", "id": "s-x"}, str(tmp_path))
    assert view["missing"] == reason and reason.replace("_", " ") in sv.render_terminal(view)


# --- text that is long, cut or not UTF-8; the pane keeps its header (pass-2 audit #6, #12) ----------------------------


def test_a_cut_inside_a_character_still_shows_the_text_and_says_it_was_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(sv, "_MAX_TEXT_BYTES", 10)
    f = tmp_path / "x.md"
    f.write_bytes(b"123456789\xc3\xa9 and more")  # the cut falls inside the two-byte e-acute
    text, truncated = sv._read_text_ex(f)
    assert text.startswith("123456789") and truncated is True


def test_latin_1_text_is_shown_not_dropped(tmp_path):
    f = tmp_path / "x.txt"
    f.write_bytes("café crème".encode("latin-1"))
    text, _ = sv._read_text_ex(f)
    assert text == "café crème"


def test_the_pane_keeps_the_header_and_fits_the_terminal():
    view = {
        "title": "T",
        "type": "t",
        "display": "text",
        "visibility": "local",
        "id": "i",
        "text": "\n".join(f"line {n}" for n in range(500)),
    }
    out = sv.render_terminal(view, max_lines=20)
    lines = out.splitlines()
    assert lines[0] == "T" and len(lines) <= 20 and "more lines" in lines[-1] and "--to browser" in lines[-1]


# --- the browser page by type: code highlighted, csv as a table, json pretty (goal c2e98118) ------------------------


def _text_view(name, text, display="text"):
    return {
        "title": name,
        "type": "document",
        "display": display,
        "visibility": "local",
        "id": "x",
        "path": f"/p/{name}",
        "text": text,
    }


def test_code_is_highlighted_and_stays_inert():
    page = sv.render_html(_text_view("tool.py", "def f():\n    return '<script>alert(1)</script>'\n"))
    assert "<span" in page and "def" in page and "<script>alert(1)</script>" not in page


def test_csv_renders_as_a_table_with_escaped_cells():
    page = sv.render_html(_text_view("data.csv", "name,score\nada,<b>9</b>\n"))
    assert "<table" in page and "<th>name</th>" in page and "&lt;b&gt;9&lt;/b&gt;" in page


def test_json_is_pretty_printed():
    import html as _h
    import re

    page = sv.render_html(_text_view("x.json", '{"a":1,"b":[1,2]}'))
    assert '"a": 1,\n  "b": [' in _h.unescape(re.sub(r"<[^>]+>", "", page))


def test_a_pdf_address_whose_file_is_not_a_pdf_is_not_embedded(tmp_path):
    """Second sweep A5: the embed took the file's own type, so an .svg behind a 'pdf' address could run script."""
    f = tmp_path / "y.svg"
    f.write_text("<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>")
    view = {"title": "T", "type": "document", "display": "pdf", "visibility": "local", "id": "x", "path": str(f)}
    page = sv.render_html(view)
    assert "<embed" not in page and "not a PDF" in page


def test_a_real_pdf_without_an_extension_is_embedded(tmp_path):
    f = tmp_path / "report"
    f.write_bytes(b"%PDF-1.4 minimal")
    view = {"title": "T", "type": "document", "display": "pdf", "visibility": "local", "id": "x", "path": str(f)}
    page = sv.render_html(view)
    assert "<embed" in page and "data:application/pdf;base64," in page  # typed as a PDF, not octet-stream
