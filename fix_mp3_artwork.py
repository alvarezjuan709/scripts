#!/usr/bin/env python3
"""
fix_mp3_artwork.py
------------------
Scans a folder for MP3 and M4A files missing embedded artwork, searches the
iTunes Search API for the best match, downloads the highest-resolution cover
art, and embeds it into the file using mutagen.

Usage:
    python fix_mp3_artwork.py /path/to/music/folder [--dry-run] [--verbose]

Requirements:
    pip install mutagen requests pillow
"""

import argparse
import os
import sys
import time
import urllib.parse
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Missing dependency: pip install requests")

try:
    from mutagen.id3 import ID3, APIC, ID3NoHeaderError
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4, MP4Cover
except ImportError:
    sys.exit("Missing dependency: pip install mutagen")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"


def is_m4a(filepath: Path) -> bool:
    return filepath.suffix.lower() == ".m4a"


def get_tags(filepath: Path) -> dict:
    """Return a dict with 'artist', 'album', 'title' for MP3 or M4A."""
    tags = {"artist": "", "album": "", "title": ""}
    try:
        if is_m4a(filepath):
            audio = MP4(filepath)
            tags["artist"] = str(audio.tags.get("\xa9ART", [""])[0]).strip()
            tags["album"]  = str(audio.tags.get("\xa9alb", [""])[0]).strip()
            tags["title"]  = str(audio.tags.get("\xa9nam", [""])[0]).strip()
        else:
            audio = ID3(filepath)
            tags["artist"] = str(audio.get("TPE1", "")).strip()
            tags["album"]  = str(audio.get("TALB", "")).strip()
            tags["title"]  = str(audio.get("TIT2", "")).strip()
    except Exception:
        pass
    return tags


def has_artwork(filepath: Path) -> bool:
    """Return True if the file already has embedded artwork."""
    try:
        if is_m4a(filepath):
            audio = MP4(filepath)
            return bool(audio.tags and audio.tags.get("covr"))
        else:
            audio = ID3(filepath)
            return any(k.startswith("APIC") for k in audio.keys())
    except Exception:
        return False


def build_query(tags: dict, filename_stem: str) -> str:
    """Build the best iTunes search query from available tag data."""
    parts = []
    if tags["artist"]:
        parts.append(tags["artist"])
    if tags["album"]:
        parts.append(tags["album"])
    elif tags["title"]:
        parts.append(tags["title"])
    if not parts:
        parts.append(filename_stem)
    return " ".join(parts)


def search_itunes(query: str, limit: int = 5) -> list[dict]:
    """
    Search the iTunes API and return a list of result dicts.
    Each dict includes 'artworkUrl100' and optionally higher-res variants.
    """
    params = {
        "term": query,
        "media": "music",
        "entity": "album",
        "limit": limit,
    }
    try:
        resp = requests.get(ITUNES_SEARCH_URL, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        return data.get("results", [])
    except requests.RequestException as exc:
        print(f"    ⚠  iTunes API error: {exc}")
        return []


def get_best_artwork_url(results: list[dict], tags: dict) -> str | None:
    """
    Pick the most relevant result and return the highest-resolution artwork URL.
    iTunes returns 100x100; we upgrade to 3000x3000 by rewriting the URL.
    """
    if not results:
        return None

    # Score each result by how well artist/album match
    def score(r: dict) -> int:
        s = 0
        artist = r.get("artistName", "").lower()
        album = r.get("collectionName", "").lower()
        if tags["artist"] and tags["artist"].lower() in artist:
            s += 2
        if tags["album"] and tags["album"].lower() in album:
            s += 3
        return s

    best = max(results, key=score)
    url100 = best.get("artworkUrl100", "")
    if not url100:
        return None
    # Upgrade to highest available resolution (3000x3000)
    return url100.replace("100x100bb", "3000x3000bb")


def download_image(url: str) -> bytes | None:
    """Download image bytes from a URL."""
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        return resp.content
    except requests.RequestException as exc:
        print(f"    ⚠  Image download error: {exc}")
        return None


def embed_artwork(filepath: Path, image_data: bytes, mime: str = "image/jpeg") -> bool:
    """Embed artwork into an MP3 or M4A file."""
    try:
        if is_m4a(filepath):
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio = MP4(filepath)
            if audio.tags is None:
                audio.add_tags()
            audio.tags["covr"] = [MP4Cover(image_data, imageformat=fmt)]
            audio.save()
        else:
            try:
                audio = ID3(filepath)
            except ID3NoHeaderError:
                audio = ID3()
            audio.delall("APIC")
            audio["APIC"] = APIC(
                encoding=3,   # UTF-8
                mime=mime,
                type=3,       # Front cover
                desc="Cover",
                data=image_data,
            )
            audio.save(filepath)
        return True
    except Exception as exc:
        print(f"    ✗  Failed to embed artwork: {exc}")
        return False


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def process_folder(folder: Path, dry_run: bool, verbose: bool) -> None:
    audio_files = sorted(
        list(folder.rglob("*.mp3")) + list(folder.rglob("*.m4a"))
    )

    if not audio_files:
        print(f"No MP3 or M4A files found in: {folder}")
        return

    missing = [f for f in audio_files if not has_artwork(f)]
    already_ok = len(audio_files) - len(missing)

    print(f"\n📂  Folder : {folder}")
    print(f"🎵  Total files     : {len(audio_files)}")
    print(f"✅  Already have art: {already_ok}")
    print(f"🔍  Missing artwork : {len(missing)}\n")

    if not missing:
        print("Nothing to do — all files already have artwork!")
        return

    updated = 0
    skipped = 0
    failed = 0

    for i, filepath in enumerate(missing, 1):
        rel = filepath.relative_to(folder)
        fmt_label = "M4A" if is_m4a(filepath) else "MP3"
        print(f"[{i}/{len(missing)}] [{fmt_label}] {rel}")

        tags = get_tags(filepath)
        query = build_query(tags, filepath.stem)

        if verbose:
            print(f"    → Tags  : artist={tags['artist']!r}  "
                  f"album={tags['album']!r}  title={tags['title']!r}")
            print(f"    → Query : {query!r}")

        results = search_itunes(query)

        if not results:
            print("    ✗  No iTunes results found — skipping.")
            skipped += 1
            continue

        art_url = get_best_artwork_url(results, tags)
        if not art_url:
            print("    ✗  Could not extract artwork URL — skipping.")
            skipped += 1
            continue

        if verbose:
            print(f"    → Art URL: {art_url}")

        if dry_run:
            print(f"    🔎 [DRY RUN] Would download and embed artwork.")
            updated += 1
            time.sleep(0.2)  # be polite to the API
            continue

        image_data = download_image(art_url)
        if not image_data:
            print("    ✗  Could not download image — skipping.")
            failed += 1
            continue

        # Detect MIME type (iTunes returns JPEG by default)
        mime = "image/jpeg"
        if art_url.lower().endswith(".png"):
            mime = "image/png"

        if embed_artwork(filepath, image_data, mime):
            size_kb = len(image_data) / 1024
            print(f"    ✓  Artwork embedded ({size_kb:.0f} KB)")
            updated += 1
        else:
            failed += 1

        # Polite delay to avoid hammering the iTunes API
        time.sleep(0.4)

    print("\n" + "─" * 50)
    print(f"  Updated : {updated}")
    print(f"  Skipped : {skipped}")
    print(f"  Failed  : {failed}")
    if dry_run:
        print("  (Dry-run mode — no files were modified)")
    print("─" * 50 + "\n")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Find MP3/M4A files missing artwork and update them via iTunes."
    )
    parser.add_argument(
        "folder",
        type=Path,
        help="Path to the folder containing MP3/M4A files (searched recursively).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without modifying any files.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print detailed tag and URL information for each file.",
    )

    args = parser.parse_args()

    folder = args.folder.resolve()
    if not folder.is_dir():
        sys.exit(f"Error: '{folder}' is not a valid directory.")

    process_folder(folder, dry_run=args.dry_run, verbose=args.verbose)


if __name__ == "__main__":
    main()
