#!/usr/bin/env python3
"""
lyrics_to_mp3.py — Find and embed lyrics into MP3 and M4A files for iPod display.

Scans a folder for MP3/M4A files, reads their artist/title tags, fetches lyrics
from the LRCLIB API (free, no key needed), and writes them as ID3 USLT
(unsynchronised lyrics) tags for MP3, or '©lyr' atoms for M4A/AAC files,
both of which iPods and most players can display.

Usage:
    python lyrics_to_mp3.py                  # process current directory
    python lyrics_to_mp3.py /path/to/music   # process specific folder
    python lyrics_to_mp3.py -r /Music        # recursive (include subfolders)
    python lyrics_to_mp3.py --overwrite       # re-fetch even if lyrics exist
    python lyrics_to_mp3.py --dry-run         # preview without writing

Requirements:
    pip install mutagen requests
"""

import argparse
import os
import sys
import time
import re
from pathlib import Path

try:
    from mutagen.id3 import ID3, USLT, ID3NoHeaderError
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4
except ImportError:
    sys.exit("Error: 'mutagen' is required.\n  Install it with:  pip install mutagen")

try:
    import requests
except ImportError:
    sys.exit("Error: 'requests' is required.\n  Install it with:  pip install requests")


# ── Configuration ──────────────────────────────────────────────────────────

LRCLIB_API = "https://lrclib.net/api"
REQUEST_DELAY = 1.0  # seconds between API calls (be polite)
USER_AGENT = "lyrics_to_mp3/1.0 (https://github.com/user/lyrics_to_mp3)"

SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".m4b", ".aac"}


# ── Helpers ────────────────────────────────────────────────────────────────

def clean_title(title: str) -> str:
    """Remove common suffixes like (feat. X), [Remastered], etc."""
    title = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    title = re.sub(r"\s*-\s*(feat|ft)\.?\s.*", "", title, flags=re.IGNORECASE)
    return title.strip()


def is_m4a(filepath: str) -> bool:
    return Path(filepath).suffix.lower() in {".m4a", ".m4b", ".aac"}


def get_file_info(filepath: str) -> tuple[str | None, str | None, float | None]:
    """Return (artist, title, duration_seconds) from an audio file's tags."""
    try:
        if is_m4a(filepath):
            audio = MP4(filepath)
            tags = audio.tags or {}
            artist = str(tags.get("©ART", [None])[0] or "") or None
            title  = str(tags.get("©nam", [None])[0] or "") or None
            duration = audio.info.length if audio.info else None
        else:
            audio = MP3(filepath)
            tags = audio.tags
            if tags is None:
                return None, None, None
            artist = str(tags.get("TPE1", "")) or None
            title  = str(tags.get("TIT2", "")) or None
            duration = audio.info.length if audio.info else None

        return artist, title, duration
    except Exception:
        return None, None, None


def has_lyrics(filepath: str) -> bool:
    """Check if the file already has embedded lyrics."""
    try:
        if is_m4a(filepath):
            audio = MP4(filepath)
            tags = audio.tags or {}
            return bool(tags.get("©lyr"))
        else:
            tags = ID3(filepath)
            return any(key.startswith("USLT") for key in tags.keys())
    except (ID3NoHeaderError, Exception):
        return False


def fetch_lyrics(artist: str, title: str, duration: float | None = None) -> str | None:
    """
    Fetch lyrics from LRCLIB. Tries an exact match first (with duration),
    then falls back to a search query.
    Returns plain-text lyrics or None.
    """
    headers = {"User-Agent": USER_AGENT}

    # 1) Try exact GET endpoint
    params = {"artist_name": artist, "track_name": title}
    if duration:
        params["duration"] = int(duration)

    try:
        resp = requests.get(f"{LRCLIB_API}/get", params=params, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            lyrics = data.get("plainLyrics") or strip_timestamps(data.get("syncedLyrics"))
            if lyrics and lyrics.strip():
                return lyrics.strip()
    except requests.RequestException:
        pass

    # 2) Fallback: search endpoint with cleaned title
    cleaned = clean_title(title)
    try:
        resp = requests.get(
            f"{LRCLIB_API}/search",
            params={"q": f"{artist} {cleaned}"},
            headers=headers,
            timeout=10,
        )
        if resp.status_code == 200:
            results = resp.json()
            for item in results:
                lyrics = item.get("plainLyrics") or strip_timestamps(item.get("syncedLyrics"))
                if lyrics and lyrics.strip():
                    return lyrics.strip()
    except requests.RequestException:
        pass

    return None


def strip_timestamps(synced: str | None) -> str | None:
    """Remove [mm:ss.xx] timestamps from synced lyrics."""
    if not synced:
        return None
    return re.sub(r"\[\d{2}:\d{2}\.\d{2,3}\]\s*", "", synced)


def embed_lyrics(filepath: str, lyrics: str) -> bool:
    """Write lyrics into the file's tag (USLT for MP3, ©lyr for M4A)."""
    try:
        if is_m4a(filepath):
            audio = MP4(filepath)
            if audio.tags is None:
                audio.add_tags()
            audio.tags["©lyr"] = [lyrics]
            audio.save()
        else:
            try:
                tags = ID3(filepath)
            except ID3NoHeaderError:
                tags = ID3()

            # Remove existing lyrics frames
            to_remove = [k for k in tags.keys() if k.startswith("USLT")]
            for k in to_remove:
                del tags[k]

            tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
            tags.save(filepath, v2_version=3)  # v2.3 has best iPod compatibility

        return True
    except Exception as e:
        print(f"    ✗ Error writing tags: {e}")
        return False


# ── Main ───────────────────────────────────────────────────────────────────

def process_folder(folder: str, recursive: bool, overwrite: bool, dry_run: bool):
    """Scan a folder for MP3/M4A files and embed lyrics."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        sys.exit(f"Error: '{folder}' is not a valid directory.")

    # Collect all supported files
    audio_files = []
    if recursive:
        for ext in SUPPORTED_EXTENSIONS:
            audio_files.extend(folder.glob(f"**/*{ext}"))
    else:
        for ext in SUPPORTED_EXTENSIONS:
            audio_files.extend(folder.glob(f"*{ext}"))
    audio_files = sorted(set(audio_files))

    if not audio_files:
        print(f"No MP3 or M4A files found in {folder}")
        return

    mp3_count = sum(1 for f in audio_files if f.suffix.lower() == ".mp3")
    m4a_count = len(audio_files) - mp3_count

    stats = {"found": len(audio_files), "skipped": 0, "fetched": 0, "failed": 0, "no_tags": 0}

    print(f"\n🎵 Found {len(audio_files)} file(s) in {folder}  ({mp3_count} MP3, {m4a_count} M4A)\n")
    print("─" * 60)

    for i, audio in enumerate(audio_files, 1):
        rel = audio.relative_to(folder)
        print(f"\n[{i}/{len(audio_files)}] {rel}")

        # Check existing lyrics
        if not overwrite and has_lyrics(str(audio)):
            print("    ⏭  Lyrics already embedded (use --overwrite to replace)")
            stats["skipped"] += 1
            continue

        # Read tags
        artist, title, duration = get_file_info(str(audio))
        if not artist or not title:
            print(f"    ⚠  Missing artist/title tags — skipping")
            stats["no_tags"] += 1
            continue

        print(f"    🔍 Searching: {artist} — {title}")

        if dry_run:
            print("    🏷  (dry run — would fetch & embed here)")
            continue

        # Fetch lyrics
        lyrics = fetch_lyrics(artist, title, duration)

        if lyrics:
            if embed_lyrics(str(audio), lyrics):
                preview = lyrics[:80].replace("\n", " | ")
                print(f"    ✅ Lyrics embedded ({len(lyrics)} chars)")
                print(f"       Preview: {preview}…")
                stats["fetched"] += 1
            else:
                stats["failed"] += 1
        else:
            print(f"    ✗  No lyrics found online")
            stats["failed"] += 1

        # Rate limit
        if i < len(audio_files):
            time.sleep(REQUEST_DELAY)

    # Summary
    print("\n" + "─" * 60)
    print("📊 Summary:")
    print(f"   Total files:     {stats['found']}")
    print(f"   Lyrics added:    {stats['fetched']}")
    print(f"   Already had:     {stats['skipped']}")
    print(f"   Missing tags:    {stats['no_tags']}")
    print(f"   Not found:       {stats['failed']}")
    print()


def main():
    parser = argparse.ArgumentParser(
        description="Find and embed lyrics into MP3 and M4A files for iPod playback.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  %(prog)s                        Process current directory
  %(prog)s ~/Music/Album          Process a specific folder
  %(prog)s -r ~/Music             Recursively process all subfolders
  %(prog)s --overwrite ~/Music    Re-fetch lyrics even if already present
  %(prog)s --dry-run ~/Music      Preview what would happen
        """,
    )
    parser.add_argument("folder", nargs="?", default=".", help="Folder containing audio files (default: current dir)")
    parser.add_argument("-r", "--recursive", action="store_true", help="Include subfolders")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing lyrics")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing changes")

    args = parser.parse_args()
    process_folder(args.folder, args.recursive, args.overwrite, args.dry_run)


if __name__ == "__main__":
    main()
