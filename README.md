# filester_dl

A Python script to download all files from a [filester.me](https://filester.me) album.

Reverse-engineered from the official Extreme Picture Finder template (`filester.etmpl`). Crawls all paginated album pages, resolves each file's CDN URL via the filester API, and streams the files to disk.

## Requirements

- Python 3.10+
- `requests` and `beautifulsoup4` (see installation below)

## Installation

```bash
# Clone or download this repo, then create a virtual environment
python3 -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

```
python filester_dl.py <album_url> <output_folder> [options]
```

### Arguments

| Argument | Description |
|---|---|
| `album_url` | Full URL of the filester album, e.g. `https://filester.me/f/abc123` |
| `output_folder` | Directory to save downloaded files (created if it doesn't exist) |

### Options

| Option | Default | Description |
|---|---|---|
| `--delay-min N` | `3` | Minimum seconds to wait between downloads |
| `--delay-max N` | `5` | Maximum seconds to wait between downloads |
| `--dry-run` | off | Resolve and print download URLs without downloading anything |
| `--cookies FILE` | none | Path to a Netscape-format `cookies.txt` for private/authenticated albums |

### Examples

```bash
# Download all files from a public album
python filester_dl.py https://filester.me/f/abc123 ./downloads

# Preview what would be downloaded (no files written)
python filester_dl.py https://filester.me/f/abc123 ./downloads --dry-run

# Faster downloads (1–2s delay instead of 3–5s)
python filester_dl.py https://filester.me/f/abc123 ./downloads --delay-min 1 --delay-max 2

# Download a private album using exported browser cookies
python filester_dl.py https://filester.me/f/abc123 ./downloads --cookies cookies.txt
```

## How it works

1. Fetches the album page (`/f/{slug}`) and all paginated pages (`?page=2`, `?page=3`, …)
2. Extracts each file's slug and original filename from the page HTML (`data-name` attribute, `onclick` handlers)
3. For each file, POSTs `{"file_slug": "<slug>"}` to the filester API (`/api/public/view`) to obtain a time-limited CDN URL
4. Downloads the file from `https://cache6.filester.me/v/…`, streaming in chunks
5. Waits a random delay between each download to avoid rate-limiting

## Supported file types

Images: `jpg`, `jpeg`, `png`, `gif`, `webp`  
Video: `mp4`, `webm`, `mov`, `mkv`, `avi`, `mpg`, `mpeg`, `wmv`, `m4v`, `flv`, `f4v`  
Archives: `rar`, `zip`

Files with other extensions are skipped. Already-downloaded files are also skipped, so interrupted downloads can be safely resumed by re-running the same command.

## Private albums

If an album requires a login:

1. Log in to filester.me in your browser
2. Export your cookies as a Netscape-format `cookies.txt` file using a browser extension such as [Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) (Chrome) or [cookies.txt](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/) (Firefox)
3. Pass the file with `--cookies cookies.txt`

## Notes

- CDN download URLs are time-limited and IP-bound (generated fresh per run)
- The `--dry-run` flag is useful for verifying album access and seeing what would be downloaded before committing to a long run
- filester.me is in beta; if the site's HTML structure changes, the slug/filename parsing in `_parse_album_page` may need updating
