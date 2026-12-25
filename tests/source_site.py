"""A stand-in source site on 127.0.0.1, answering real HTTP requests.

The collector's tests talk to it through the real fetching code (curl_cffi,
cloudscraper, the retry engine), so a status code, a dropped connection or a
flawed feed behaves as it would from a web server. Nothing leaves the machine.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def book_hash(number: int) -> str:
    return f"{number:040x}"


def book_page(number: int) -> str:
    """A detail page with a realistic amount of markup around the hash row."""
    return (
        "<!DOCTYPE html><html><head><title>Book</title></head><body>"
        '<div class="post"><div class="postTitle"><h1>Book</h1></div>'
        '<div class="postContent"><table class="torrent_info">'
        "<tr><td>Tracker:</td><td>udp://tracker.example:80/announce</td></tr>"
        f"<tr><td>Info Hash:</td><td>{book_hash(number)}</td></tr>"
        "</table></div></div></body></html>"
    )


class SourceSite:
    """Paths map to (status, body), or to None to drop the connection."""

    def __init__(self) -> None:
        self.pages: dict[str, tuple[int, str] | None] = {}
        self.requests: list[str] = []
        self.url = ""

    def feed(self, numbers: list[int], *, extra: str = "") -> None:
        items = "".join(
            f"<item><title>Book {n}</title><link>{self.url}/book-{n}/</link></item>"
            for n in numbers
        )
        self.pages["/rss"] = (
            200,
            '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>Audiobooks</title>{extra}{items}</channel></rss>",
        )

    def books(self, numbers: list[int]) -> None:
        for n in numbers:
            self.pages[f"/book-{n}/"] = (200, book_page(n))

    def count(self, path: str) -> int:
        return self.requests.count(path)


@contextmanager
def source_site() -> Iterator[SourceSite]:
    site = SourceSite()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            site.requests.append(self.path)
            page = site.pages.get(self.path, (404, "<html><h1>Not Found</h1></html>"))
            if page is None:
                self.close_connection = True
                self.connection.close()
                return
            body = page[1].encode("utf-8")
            self.send_response(page[0])
            self.send_header("Content-Type", "text/html; charset=UTF-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    site.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield site
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
