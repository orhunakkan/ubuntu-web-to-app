"""Find a website's name and every icon it offers."""

from __future__ import annotations

import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from .icons import load_image
from .store import site_of

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)
MAX_PAGE = 2 * 1024 * 1024
MAX_IMAGE = 4 * 1024 * 1024
MAX_CANDIDATES = 12


@dataclass
class Candidate:
    url: str
    image: Image.Image
    label: str


@dataclass
class SiteInfo:
    url: str
    name: str = ""
    candidates: list[Candidate] = field(default_factory=list)


def _get(url: str, limit: int, timeout: float) -> tuple[bytes, str, str]:
    """Return the body, final address and content type of url."""
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*;q=0.8,*/*;q=0.7",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        error.close()
        raise
    with response:
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("too large")
        return body, response.geturl(), response.headers.get_content_charset() or ""


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.icons: list[tuple[str, str]] = []  # (href, sizes)
        self.manifest = ""
        self.names: dict[str, str] = {}
        self.base = ""
        self._in_title = False
        self._title = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link":
            rel = a.get("rel", "").lower().split()
            href = a.get("href", "").strip()
            if not href:
                return
            if "manifest" in rel and not self.manifest:
                self.manifest = href
            elif {"icon", "apple-touch-icon", "apple-touch-icon-precomposed", "fluid-icon"} & set(rel):
                self.icons.append((href, a.get("sizes", "")))
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:site_name", "application-name", "apple-mobile-web-app-title") and a.get("content"):
                self.names.setdefault(key, a["content"].strip())
        elif tag == "base" and a.get("href") and not self.base:
            self.base = a["href"]
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self._title.append(data)

    @property
    def title(self) -> str:
        return " ".join("".join(self._title).split())


def name_from_title(title: str) -> str:
    """'Inbox (3) – Something · GitHub' → the shortest meaningful part."""
    title = re.sub(r"^\(\d+\+?\)\s*", "", title).strip()
    parts = [p.strip() for p in re.split(r"\s+[-|–—·•:]\s+", title) if p.strip()]
    if not parts:
        return ""
    return min(parts, key=len) if len(parts) > 1 else parts[0]


def name_from_host(host: str) -> str:
    """'drive.google.com' → 'Google Drive', 'www.example.com' → 'Example'."""
    host = (host or "").lower().rstrip(".").removeprefix("www.")
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    site = site_of(host)
    brand = site.split(".")[0].capitalize()
    rest = host.removesuffix(site).rstrip(".")
    return f"{brand} {rest.split('.')[-1].capitalize()}" if rest else brand


def _same_host(a: str, b: str) -> bool:
    """Whether two addresses are on one host, counting www. and the bare name as one."""
    def host(u: str) -> str:
        return (urlsplit(u).hostname or "").removeprefix("www.")
    return host(a) == host(b)


def _standard_icons(page_url: str) -> list[tuple[str, int]]:
    """The icon files most sites keep at a fixed place, whatever the page says."""
    parts = urlsplit(page_url)
    root = f"{parts.scheme}://{parts.netloc}"
    return [(f"{root}/favicon.ico", 0), (f"{root}/apple-touch-icon.png", 180)]


def _size_hint(sizes: str) -> int:
    best = 0
    for match in re.finditer(r"(\d+)x(\d+)", sizes.lower()):
        best = max(best, int(match.group(1)))
    return 512 if "any" in sizes.lower() else best


def _fingerprint(image: Image.Image) -> bytes:
    """A tiny copy of the picture on white, for spotting the same logo twice."""
    flat = Image.new("RGBA", image.size, (255, 255, 255, 255))
    flat.alpha_composite(image)
    return flat.convert("L").resize((16, 16), Image.BILINEAR).tobytes()


def _similar(a: bytes, b: bytes) -> bool:
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a) < 12


def fetch_site(url: str, timeout: float = 10) -> SiteInfo:
    """Download url and collect its name and icons. Raises OSError if the site
    can't be reached at all; broken icons are skipped."""
    parser = _PageParser()
    page_error = None
    try:
        body, final_url, charset = _get(url, MAX_PAGE, timeout)
        parser.feed(body.decode(charset or "utf-8", errors="replace"))
    except HTTPError as error:
        # Some sites turn away anything that isn't a full browser, but their
        # standard icon files are usually still there.
        page_error, final_url = error, url
    except (ValueError, AssertionError):
        final_url = locals().get("final_url", url)
    base = urljoin(final_url, parser.base) if parser.base else final_url

    hrefs: list[tuple[str, int]] = [(urljoin(base, h), _size_hint(s)) for h, s in parser.icons]
    names = dict(parser.names)

    if parser.manifest:
        manifest_url = urljoin(base, parser.manifest)
        try:
            data = json.loads(_get(manifest_url, MAX_PAGE, timeout)[0])
            for key in ("short_name", "name"):
                if isinstance(data.get(key), str) and data[key].strip():
                    names.setdefault("manifest", data[key].strip())
            for icon in data.get("icons") or []:
                if not isinstance(icon, dict) or not icon.get("src"):
                    continue
                if "monochrome" in str(icon.get("purpose", "")):
                    continue
                hrefs.append((urljoin(manifest_url, icon["src"]), _size_hint(str(icon.get("sizes", "")))))
        except Exception:
            pass

    hrefs += _standard_icons(final_url)

    # A site that needs you signed in sends this cookie-less visit to a sign-in
    # page on another host (drive.google.com → accounts.google.com). That page's
    # icon and title belong to the sign-in service, not the app, so try the
    # address that was asked for first and fall back to the page's icons only
    # if it has none.
    detour = not _same_host(url, final_url)
    unique = _collect(_standard_icons(url), timeout) if detour else []
    if not unique:
        unique = _collect(hrefs, timeout)

    if page_error is not None and not unique:
        raise page_error

    if detour:
        name = name_from_host(urlsplit(url).hostname or "")
    else:
        name = (
            names.get("manifest")
            or names.get("application-name")
            or names.get("apple-mobile-web-app-title")
            or names.get("og:site_name")
            or name_from_title(parser.title)
            or name_from_host(urlsplit(final_url).hostname or "")
        )
    return SiteInfo(url=final_url, name=name[:60], candidates=unique[:MAX_CANDIDATES])


def _collect(hrefs: list[tuple[str, int]], timeout: float) -> list[Candidate]:
    """Download the pictures at hrefs and keep one copy of each distinct logo,
    biggest first; broken or blank pictures are skipped."""
    # Biggest first, so the best picture is downloaded even if we hit the cap.
    seen, ordered = set(), []
    for href, hint in sorted(hrefs, key=lambda h: -h[1]):
        if href not in seen and urlsplit(href).scheme in ("http", "https", "data"):
            seen.add(href)
            ordered.append(href)
    ordered = ordered[: MAX_CANDIDATES + 4]

    def download(href: str) -> Candidate | None:
        try:
            image = load_image(_get(href, MAX_IMAGE, timeout)[0])
        except Exception:
            return None
        if image.width < 8 or image.getchannel("A").getbbox() is None:
            return None
        return Candidate(url=href, image=image, label=f"{max(image.size)} px")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = [c for c in pool.map(download, ordered) if c is not None]

    # Sites offer the same logo at a dozen sizes; keep only the biggest copy.
    unique, fingerprints = [], []
    for candidate in sorted(results, key=lambda c: -(c.image.width * c.image.height)):
        fingerprint = _fingerprint(candidate.image)
        if not any(_similar(fingerprint, seen) for seen in fingerprints):
            fingerprints.append(fingerprint)
            unique.append(candidate)
    return unique
