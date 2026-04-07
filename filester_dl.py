#!/usr/bin/env python3
"""
filester_dl.py — Download all files from a filester.me album.

Usage:
    python filester_dl.py <album_url> <output_folder> [options]

Options:
    --delay-min N    Minimum seconds between downloads (default: 3)
    --delay-max N    Maximum seconds between downloads (default: 5)
    --dry-run        Resolve URLs without downloading
    --cookies FILE   Netscape cookies.txt for authenticated sessions

Note: If the album is private, log in via a browser first and export your
      session cookies (use --cookies path/to/cookies.txt in Netscape format).
"""

import argparse
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("Missing dependencies. Install with:\n  pip install requests beautifulsoup4")
    sys.exit(1)

BASE_URL = "https://filester.me"
CDN_BASE = "https://cache6.filester.me"
API_URL = f"{BASE_URL}/api/public/view"

TARGET_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
    ".mp4", ".webm", ".mov", ".mkv", ".avi",
    ".mpg", ".mpeg", ".wmv", ".m4v", ".flv", ".f4v",
    ".rar", ".zip",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": BASE_URL,
}


def make_session(cookies_file: str | None = None) -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    if cookies_file:
        import http.cookiejar
        jar = http.cookiejar.MozillaCookieJar(cookies_file)
        jar.load(ignore_discard=True, ignore_expires=True)
        session.cookies = jar
    return session


def _parse_album_page(html: str) -> list[tuple[str, str]]:
    """Return (slug, filename) pairs from an album page.

    The page renders file items as <div> tags with:
      data-name="Some File.mp4"
      onclick="window.location.href='/d/aVoIjdr'"
    rather than plain <a href> links.
    """
    main_match = re.search(r"<main[\s>]", html, re.IGNORECASE)
    btn_match = re.search(r'<a\s+id=["\']downloadButton["\']', html, re.IGNORECASE)
    start = main_match.start() if main_match else 0
    end = btn_match.start() if btn_match else len(html)
    body = html[start:end]

    soup = BeautifulSoup(body, "html.parser")
    seen: set[str] = set()
    results: list[tuple[str, str]] = []

    slug_re = re.compile(r"/d/([A-Za-z0-9_-]+)")

    for tag in soup.find_all(True):
        onclick = tag.get("onclick", "")
        m = slug_re.search(onclick)
        if not m:
            # Also check href
            href = tag.get("href", "")
            m = slug_re.search(href)
        if not m:
            continue
        slug = m.group(1)
        if slug in seen:
            continue
        seen.add(slug)
        filename = tag.get("data-name", "")
        results.append((slug, filename))

    return results


def get_files(session: requests.Session, album_url: str) -> list[tuple[str, str]]:
    """Crawl all album pages and return (slug, filename) pairs."""
    all_files: list[tuple[str, str]] = []
    seen_slugs: set[str] = set()
    page = 1

    if not album_url.startswith("http"):
        album_url = "https://" + album_url
    base_album_url = album_url.rstrip("/")

    while True:
        url = base_album_url if page == 1 else f"{base_album_url}?page={page}"
        print(f"  Fetching album page {page}: {url}")
        try:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"  WARNING: Failed to fetch {url}: {e}")
            break

        pairs = _parse_album_page(resp.text)
        if not pairs:
            break

        for slug, name in pairs:
            if slug not in seen_slugs:
                seen_slugs.add(slug)
                all_files.append((slug, name))

        if f"?page={page + 1}" in resp.text or f"page={page + 1}" in resp.text:
            page += 1
        else:
            break

    return all_files


def resolve_download_url(session: requests.Session, file_slug: str) -> str | None:
    """Call the filester API to get the CDN download URL for a file slug."""
    try:
        resp = session.post(
            API_URL,
            json={"file_slug": file_slug},
            headers={"content-type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  WARNING: API request failed for slug '{file_slug}': {e}")
        return None

    m = re.search(r'"view_url"\s*:\s*"(/v/[^"]+)"', resp.text)
    if not m:
        print(f"  WARNING: No view_url in API response for '{file_slug}': {resp.text[:200]}")
        return None

    return CDN_BASE + m.group(1)


def _filename_from_disposition(resp: requests.Response) -> str:
    """Extract filename from Content-Disposition header, if present."""
    cd = resp.headers.get("content-disposition", "")
    m = re.search(r'filename\*=UTF-8\'\'(.+)', cd)
    if m:
        from urllib.parse import unquote
        return unquote(m.group(1).strip())
    m = re.search(r'filename=["\']?([^"\';\r\n]+)', cd)
    if m:
        return m.group(1).strip().strip('"\'')
    return ""


def _sanitize(name: str) -> str:
    """Remove characters that are invalid in filenames."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()


def download_file(
    session: requests.Session,
    url: str,
    output_dir: Path,
    hint_name: str = "",
) -> bool:
    """Stream-download a file to output_dir. Returns True on success."""
    try:
        with session.get(url, stream=True, timeout=120) as resp:
            resp.raise_for_status()

            # Determine filename: hint from album page > Content-Disposition > URL path
            filename = _sanitize(hint_name) if hint_name else ""
            if not filename:
                filename = _sanitize(_filename_from_disposition(resp))
            if not filename:
                filename = _sanitize(Path(urlparse(url).path).name)
            if not filename:
                print(f"  WARNING: Could not determine filename for {url}")
                return False

            ext = Path(filename).suffix.lower()
            if ext not in TARGET_EXTENSIONS:
                print(f"  SKIP (unsupported extension '{ext}'): {filename}")
                return False

            dest = output_dir / filename
            if dest.exists():
                print(f"  SKIP (already exists): {filename}")
                return True

            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    f.write(chunk)
                    downloaded += len(chunk)

            if total and downloaded < total:
                print(f"  WARNING: Incomplete ({downloaded}/{total} bytes): {filename}")
                dest.unlink(missing_ok=True)
                return False

    except requests.RequestException as e:
        print(f"  WARNING: Download failed for {hint_name or url}: {e}")
        return False

    print(f"  -> Saved {filename} ({downloaded:,} bytes)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Download all files from a filester.me album.")
    parser.add_argument("album_url", help="Album URL, e.g. https://filester.me/f/my-album")
    parser.add_argument("output_folder", help="Folder to save downloaded files")
    parser.add_argument("--delay-min", type=float, default=3.0, metavar="N",
                        help="Minimum seconds between downloads (default: 3)")
    parser.add_argument("--delay-max", type=float, default=5.0, metavar="N",
                        help="Maximum seconds between downloads (default: 5)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Resolve download URLs without actually downloading")
    parser.add_argument("--cookies", metavar="FILE",
                        help="Netscape cookies.txt file for authenticated sessions")
    args = parser.parse_args()

    output_dir = Path(args.output_folder)
    if not args.dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)

    session = make_session(args.cookies)

    print(f"Crawling album: {args.album_url}")
    files = get_files(session, args.album_url)

    if not files:
        print("No files found. Check the album URL or try --cookies if it's private.")
        sys.exit(1)

    print(f"Found {len(files)} file(s). Resolving download URLs...\n")

    ok = 0
    for i, (slug, name) in enumerate(files, 1):
        label = name or slug
        print(f"[{i}/{len(files)}] {label}")
        url = resolve_download_url(session, slug)
        if not url:
            continue

        if args.dry_run:
            print(f"  DRY-RUN URL: {url}")
        else:
            success = download_file(session, url, output_dir, hint_name=name)
            if success:
                ok += 1

        if i < len(files):
            delay = random.uniform(args.delay_min, args.delay_max)
            time.sleep(delay)

    if not args.dry_run:
        print(f"\nDone. {ok}/{len(files)} file(s) downloaded to '{output_dir}'.")


if __name__ == "__main__":
    main()
