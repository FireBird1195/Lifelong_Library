"""Web articles: the saved page is the evidence; the article is read from it, not the menus.

Every page here is written by the test. ``lib save`` is tested against a small web
server on this computer, so no test reaches the internet.
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lifelong import anchors, catalogue
from lifelong import fetch as fetching
from lifelong import search as searching
from lifelong.cli import app
from lifelong.parsers import UnreadableFile, web

SOIL = "Healthy soil grows healthy plants, so feed the soil and not the plant. " * 3
WATER = "Water deeply once a week rather than a little every day, so roots grow down. " * 3


def page(body: str, head: str = "") -> str:
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>The Quiet Garden | Garden News</title>"
        f"{head}</head><body>{body}</body></html>"
    )


ARTICLE = page(
    head=(
        '<meta property="og:title" content="The Quiet Garden">'
        '<meta name="author" content="A. Gardener">'
        '<meta property="article:published_time" content="2019-04-02T08:00:00Z">'
        '<link rel="canonical" href="https://garden.example/quiet">'
        "<script>var tracking = 'do not index me';</script>"
    ),
    body=(
        '<nav><a href="/">Home</a> <a href="/news">News</a></nav>'
        '<div class="cookie-banner">We use cookies. Accept?</div>'
        "<header><p>Garden News, the paper for growers</p></header>"
        "<article><h1>The Quiet Garden</h1>"
        f"<p>{SOIL}</p>"
        '<div class="share-buttons"><button>Share</button> Tweet this</div>'
        f"<h2>Water and Roots</h2><p>{WATER}</p>"
        '<aside class="related">Related: ten tomato tips</aside>'
        "</article>"
        '<section id="comments"><p>First! Great article.</p></section>'
        "<footer>Copyright Garden News</footer>"
    ),
)


def write(tmp_path: Path, name: str, html: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / name
    path.write_bytes(html.encode(encoding))
    return path


# ---- reading ------------------------------------------------------------------------------


def test_only_the_article_is_read(tmp_path):
    result = web.parse_web(write(tmp_path, "a.html", ARTICLE))
    text = "\n".join(b.text for b in result.blocks)
    assert "feed the soil" in text and "roots grow down" in text
    for noise in ("Home", "cookies", "paper for growers", "Share", "Tweet", "Related",
                  "First!", "Copyright", "tracking"):  # fmt: skip
        assert noise not in text, noise


def test_sections_follow_the_pages_own_headings(tmp_path):
    result = web.parse_web(write(tmp_path, "a.html", ARTICLE))
    assert [b.printed_label for b in result.blocks] == ["The Quiet Garden", "Water and Roots"]
    assert result.blocks[1].text.startswith("Water and Roots\nWater deeply")


def test_title_author_date_and_address_come_from_the_page(tmp_path):
    result = web.parse_web(write(tmp_path, "a.html", ARTICLE))
    assert result.title == "The Quiet Garden"  # og:title, without the site name
    assert result.author == "A. Gardener"
    assert result.published == "2019-04-02"
    assert result.source_url == "https://garden.example/quiet"


def test_a_page_without_an_article_tag_reads_its_main_or_body(tmp_path):
    main = page(f"<nav>Menu</nav><div role='main'><p>{SOIL}</p></div><footer>Foot</footer>")
    assert web.parse_web(write(tmp_path, "m.html", main)).blocks[0].text == SOIL.strip()
    body = page(f"<nav>Menu</nav><div><p>{SOIL}</p><p>{WATER}</p></div><footer>Foot</footer>")
    text = web.parse_web(write(tmp_path, "b.html", body)).blocks[0].text
    assert text == SOIL.strip() + "\n" + WATER.strip()


def test_an_empty_article_tag_falls_back_to_the_body(tmp_path):
    html = page(f"<article><p>Teaser.</p></article><div><p>{SOIL}</p></div>")
    assert "feed the soil" in web.parse_web(write(tmp_path, "e.html", html)).blocks[0].text


def test_declared_encodings_are_respected(tmp_path):
    html = page(f"<article><p>Café gardens bloom. {SOIL}</p></article>").replace(
        "charset='utf-8'", "charset='windows-1252'"
    )
    result = web.parse_web(write(tmp_path, "w.html", html, "cp1252"))
    assert result.blocks[0].text.startswith("Café gardens bloom.")


def test_unclosed_and_self_closing_tags_do_not_swallow_the_article(tmp_path):
    html = page(f"<article><p>{SOIL}<br><img src=x><div class='ad'/><p>{WATER}</article>")
    text = web.parse_web(write(tmp_path, "u.html", html)).blocks[0].text
    assert "feed the soil" in text and "roots grow down" in text


@pytest.mark.parametrize(
    ("html", "reason"),
    [
        ("just words, no markup at all " * 20, "does not look like a web page"),
        (page("<nav>Menu</nav><p>Please log in.</p>"), "almost no article text"),
    ],
)
def test_pages_without_an_article_are_refused_with_a_reason(tmp_path, html, reason):
    with pytest.raises(UnreadableFile, match=reason):
        web.parse_web(write(tmp_path, "x.html", html))


# ---- importing and citing -----------------------------------------------------------------


def test_a_saved_page_imports_as_a_dated_article_you_can_cite(lib, tmp_path):
    receipt = lib.add_file(write(tmp_path, "quiet.html", ARTICLE))
    work = lib.conn.execute("SELECT title, author, kind FROM work").fetchone()
    assert tuple(work) == ("The Quiet Garden", "A. Gardener", "article")
    facts = catalogue.current(lib.conn, receipt.work_id)
    assert facts["first_published"].value == "2019-04-02"
    assert facts["first_published"].source == "file"
    edition = lib.conn.execute("SELECT source_url FROM edition").fetchone()
    assert edition["source_url"] == "https://garden.example/quiet"
    hit = searching.search(lib.conn, "roots grow down")[0]
    assert hit.location == "section 2, in Water and Roots"
    anchor = anchors.pin(lib.conn, receipt.edition_id, 2, "Water and Roots")
    assert anchors.resolve(lib.conn, anchor).status == "ok"


# ---- lib save -----------------------------------------------------------------------------


class _Site:
    """A tiny web server on this computer; ``pages`` maps a path to (type, body)."""

    def __init__(self):
        pages = self.pages = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/old":
                    self.send_response(301)
                    self.send_header("Location", "/quiet")
                    self.end_headers()
                    return
                if self.path not in pages:
                    self.send_error(404, "Not Found")
                    return
                kind, body = pages[self.path]
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site():
    s = _Site()
    yield s
    s.close()


def _plain(html: str) -> str:
    """The article without its canonical link, so the server's address is the one kept."""
    return html.replace('<link rel="canonical" href="https://garden.example/quiet">', "")


def test_saving_a_page_keeps_it_as_evidence(lib, site):
    site.pages["/quiet"] = ("text/html; charset=utf-8", _plain(ARTICLE))
    receipt = fetching.save(lib, site.url + "/old")  # follows the redirect
    assert receipt.status == "ready"
    edition = lib.conn.execute("SELECT label, source_url FROM edition").fetchone()
    assert edition["source_url"] == site.url + "/quiet"
    assert edition["label"].startswith("saved ")
    stored = lib.blobs.path_for(
        lib.conn.execute("SELECT blob_sha256 FROM edition").fetchone()[0]
    ).read_bytes()
    assert stored == _plain(ARTICLE).encode("utf-8")  # the page exactly as it was served


def test_saving_again_adds_an_edition_only_when_the_page_changed(lib, site):
    site.pages["/quiet"] = ("text/html", _plain(ARTICLE))
    first = fetching.save(lib, site.url + "/quiet")
    assert fetching.save(lib, site.url + "/quiet").status == "reused"
    site.pages["/quiet"] = ("text/html", _plain(ARTICLE).replace("once a week", "twice a week"))
    second = fetching.save(lib, site.url + "/quiet")
    assert second.work_id == first.work_id and second.edition_id != first.edition_id
    assert lib.conn.execute("SELECT count(*) FROM edition").fetchone()[0] == 2


@pytest.mark.parametrize(
    ("path", "kind", "reason"),
    [
        ("/missing", "text/html", "404"),
        ("/file.pdf", "application/pdf", "not a web page"),
    ],
)
def test_pages_that_cannot_be_saved_say_why(lib, site, path, kind, reason):
    site.pages["/file.pdf"] = ("application/pdf", "%PDF-1.4")
    with pytest.raises(fetching.FetchError, match=reason):
        fetching.save(lib, site.url + path)


def test_only_web_addresses_are_fetched(lib):
    with pytest.raises(fetching.FetchError, match="only http and https"):
        fetching.save(lib, "file:///etc/passwd")


def test_the_save_command(site, tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    site.pages["/quiet"] = ("text/html", _plain(ARTICLE))
    out = CliRunner().invoke(app, ["save", site.url + "/quiet"])
    assert out.exit_code == 0 and "ready" in out.output and "2 sections" in out.output, out.output
