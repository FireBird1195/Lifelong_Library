"""Save a web page: fetch it once, keep the bytes as evidence, read the article from them.

Saving the same address again later keeps both copies: the new one becomes a new edition
of the same work, so a citation to what the page said in March still opens what it said
in March, even after the page is rewritten. If the page has not changed, nothing is
added (the bytes hash the same).

Only the HTML is saved, not images or scripts: the text is what is searched and cited.
For a page that only shows its text after JavaScript runs, or one behind a login, save it
from the browser (Save Page As, or the SingleFile extension) and ``lib add`` the file.
"""

import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .archive import Library, Receipt
from .clock import utc_now

MAX_BYTES = 20_000_000
TIMEOUT_SECONDS = 30
HTML_TYPES = ("text/html", "application/xhtml+xml")
# A plain, generic name: no personal details leave the computer with a request.
USER_AGENT = "Mozilla/5.0 (compatible; LifelongLibrary/0.1; personal archive)"


class FetchError(RuntimeError):
    """The page could not be saved; the message says why."""


def download(url: str) -> tuple[bytes, str]:
    """The page's bytes and its final address (after redirects)."""
    if urlsplit(url).scheme not in ("http", "https"):
        raise FetchError("only http and https addresses can be saved")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            kind = (response.headers.get_content_type() or "").lower()
            if kind not in HTML_TYPES:
                raise FetchError(
                    f"{url} is {kind or 'not a web page'}, not a web page;"
                    " download the file and lib add it instead"
                )
            data = response.read(MAX_BYTES + 1)
            final = response.geturl()
    except urllib.error.HTTPError as exc:
        raise FetchError(f"{url} answered {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise FetchError(f"could not reach {url}: {reason}") from exc
    if len(data) > MAX_BYTES:
        raise FetchError(f"{url} is larger than any article should be")
    return data, final


def _file_name(url: str) -> str:
    parts = urlsplit(url)
    slug = re.sub(r"[^\w-]+", "-", f"{parts.netloc}{parts.path}").strip("-")[:80]
    return (slug or "page") + ".html"


def save(lib: Library, url: str, *, title: str | None = None) -> Receipt:
    """Fetch ``url`` and import it; a page saved before becomes a new edition of its work."""
    data, final = download(url)
    known = lib.conn.execute(
        "SELECT work_id FROM live_edition WHERE source_url IN (?, ?)"
        " ORDER BY recorded_at DESC LIMIT 1",
        (url, final),
    ).fetchone()
    with tempfile.TemporaryDirectory(prefix="lifelong-save-") as tmp:
        path = Path(tmp) / _file_name(final)
        path.write_bytes(data)
        return lib.add_file(
            path,
            work_id=known[0] if known else None,
            title=title,
            kind="article",
            label=f"saved {utc_now()[:10]}",
            source_url=final,
        )
