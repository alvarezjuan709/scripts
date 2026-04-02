#!/usr/bin/env python3
"""
check_mp3_vs_itunes.py

Compares the actual audio duration of local MP3 files against the official
track duration listed in Apple's iTunes / Apple Music catalog. Reports
mismatches that exceed a configurable tolerance (default: 5 seconds).

Uses:
  - mutagen to read the real audio stream duration from MP3 files
  - Apple's free iTunes Search API to look up official track durations
    (the `trackTimeMillis` field)

Usage:
    python check_mp3_vs_itunes.py /path/to/music/folder
    python check_mp3_vs_itunes.py /path/to/music/folder --tolerance 10
    python check_mp3_vs_itunes.py /path/to/music/folder --output results.txt

Requirements:
    pip install mutagen requests
"""

import argparse
import os
import re
import sys
import time
from pathlib import Path
from datetime import timedelta

try:
    from mutagen.mp3 import MP3
    from mutagen.id3 import ID3
    from mutagen import MutagenError
except ImportError:
    print("ERROR: 'mutagen' library is required.  pip install mutagen")
    sys.exit(1)

try:
    import requests
except ImportError:
    print("ERROR: 'requests' library is required.  pip install requests")
    sys.exit(1)


# ─── Constants ────────────────────────────────────────────────────────────────

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
# Apple rate-limits to ~20 calls/min; we pace ourselves
API_DELAY = 3.5  # seconds between API calls (safe for ~17/min)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def format_duration(seconds: float) -> str:
    """Format seconds into M:SS or H:MM:SS."""
    td = timedelta(seconds=round(seconds))
    total_secs = int(td.total_seconds())
    h, remainder = divmod(total_secs, 3600)
    m, s = divmod(remainder, 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"


def get_audio_duration(filepath: str) -> float | None:
    """Get the actual audio stream duration in seconds."""
    try:
        audio = MP3(filepath)
        return audio.info.length
    except (MutagenError, Exception):
        return None


def get_id3_metadata(filepath: str) -> dict:
    """
    Extract artist, title, and album from ID3 tags.
    Returns a dict with keys: artist, title, album (any may be None).
    """
    meta = {"artist": None, "title": None, "album": None}
    try:
        tags = ID3(filepath)

        # Title: TIT2
        if "TIT2" in tags:
            meta["title"] = str(tags["TIT2"])
        # Artist: TPE1 (lead artist)
        if "TPE1" in tags:
            meta["artist"] = str(tags["TPE1"])
        # Album: TALB
        if "TALB" in tags:
            meta["album"] = str(tags["TALB"])
    except Exception:
        pass

    return meta


def clean_query(text: str) -> str:
    """Strip common junk from tag values for a cleaner search query."""
    if not text:
        return ""
    # Remove things like "(feat. ...)", "[Deluxe Edition]", "(Remastered)", etc.
    text = re.sub(r"\(feat\..*?\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[.*?\]", "", text)
    text = re.sub(r"\(Remaster(ed)?\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\(Deluxe.*?\)", "", text, flags=re.IGNORECASE)
    return text.strip()


def search_itunes(artist: str, title: str) -> dict | None:
    """
    Query the iTunes Search API for a song matching artist + title.
    Returns the best-matching result dict or None.
    """
    query_parts = []
    if artist:
        query_parts.append(clean_query(artist))
    if title:
        query_parts.append(clean_query(title))

    if not query_parts:
        return None

    search_term = " ".join(query_parts)

    params = {
        "term": search_term,
        "media": "music",
        "entity": "song",
        "limit": 10,
    }

    try:
        resp = requests.get(ITUNES_SEARCH_URL, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        print(f" [API error: {e}]", end="")
        return None
    except ValueError:
        print(" [API returned invalid JSON]", end="")
        return None

    results = data.get("results", [])
    if not results:
        return None

    # Try to find the best match by comparing artist + track name
    artist_lower = (artist or "").lower().strip()
    title_lower = (title or "").lower().strip()

    best = None
    best_score = -1

    for r in results:
        if r.get("kind") != "song":
            continue
        if "trackTimeMillis" not in r:
            continue

        score = 0
        r_artist = (r.get("artistName") or "").lower()
        r_track = (r.get("trackName") or "").lower()

        # Exact artist match
        if artist_lower and artist_lower == r_artist:
            score += 3
        elif artist_lower and artist_lower in r_artist:
            score += 2
        elif artist_lower and r_artist in artist_lower:
            score += 1

        # Exact title match
        if title_lower and title_lower == r_track:
            score += 3
        elif title_lower and title_lower in r_track:
            score += 2
        elif title_lower and r_track in title_lower:
            score += 1

        if score > best_score:
            best_score = score
            best = r

    # Require at least some match quality
    if best and best_score >= 2:
        return best

    # Fall back to first song result if nothing scored well
    for r in results:
        if r.get("kind") == "song" and "trackTimeMillis" in r:
            return r

    return None


# ─── Scanner ──────────────────────────────────────────────────────────────────

def scan_folder(folder: str) -> list[str]:
    """Recursively find all .mp3 files."""
    mp3_files = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            if f.lower().endswith(".mp3"):
                mp3_files.append(os.path.join(root, f))
    mp3_files.sort()
    return mp3_files


def check_durations(
    folder: str,
    tolerance: float = 5.0,
    output_file: str = "duration_mismatches.txt",
):
    folder = os.path.expanduser(folder)
    if not os.path.isdir(folder):
        print(f"ERROR: '{folder}' is not a valid directory.")
        sys.exit(1)

    print(f"Scanning: {folder}")
    mp3_files = scan_folder(folder)
    total = len(mp3_files)
    print(f"Found {total} MP3 file(s).\n")

    if not mp3_files:
        print("No MP3 files found. Nothing to do.")
        return

    mismatches = []
    matched = []
    skipped = []
    no_itunes_match = []

    for i, filepath in enumerate(mp3_files, 1):
        rel_path = os.path.relpath(filepath, folder)
        meta = get_id3_metadata(filepath)
        artist = meta["artist"]
        title = meta["title"]

        label = title or os.path.splitext(os.path.basename(filepath))[0]
        if artist:
            label = f"{artist} — {label}"

        print(f"  [{i}/{total}] {label}", end="")

        # Get local audio duration
        audio_dur = get_audio_duration(filepath)
        if audio_dur is None:
            print(" — SKIPPED (can't read audio)")
            skipped.append((rel_path, label, "Could not read audio stream"))
            continue

        # Need at least a title to search
        if not title and not artist:
            print(" — SKIPPED (no ID3 tags)")
            skipped.append((rel_path, label, "No artist/title in ID3 tags"))
            continue

        # Query iTunes API
        result = search_itunes(artist, title)

        if result is None:
            print(" — NO ITUNES MATCH")
            no_itunes_match.append(
                {
                    "file": rel_path,
                    "label": label,
                    "audio_duration": audio_dur,
                }
            )
            # Rate-limit even on misses
            if i < total:
                time.sleep(API_DELAY)
            continue

        itunes_dur_ms = result["trackTimeMillis"]
        itunes_dur_sec = itunes_dur_ms / 1000.0
        itunes_artist = result.get("artistName", "?")
        itunes_track = result.get("trackName", "?")
        diff = abs(audio_dur - itunes_dur_sec)

        if diff > tolerance:
            mismatches.append(
                {
                    "file": rel_path,
                    "label": label,
                    "audio_duration": audio_dur,
                    "itunes_duration": itunes_dur_sec,
                    "itunes_artist": itunes_artist,
                    "itunes_track": itunes_track,
                    "difference": diff,
                }
            )
            print(f" — MISMATCH (Δ {diff:.1f}s)  [iTunes: {itunes_artist} - {itunes_track}]")
        else:
            matched.append(
                {
                    "file": rel_path,
                    "label": label,
                    "audio_duration": audio_dur,
                    "itunes_duration": itunes_dur_sec,
                    "difference": diff,
                }
            )
            print(f" — OK (Δ {diff:.1f}s)")

        # Respect rate limit
        if i < total:
            time.sleep(API_DELAY)

    # ─── Write report ─────────────────────────────────────────────────────────

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("=" * 72 + "\n")
        f.write("  MP3 vs iTunes Catalog — Duration Mismatch Report\n")
        f.write("=" * 72 + "\n")
        f.write(f"  Folder scanned    : {folder}\n")
        f.write(f"  Total MP3 files   : {total}\n")
        f.write(f"  Tolerance         : {tolerance} seconds\n")
        f.write(f"  Matched (OK)      : {len(matched)}\n")
        f.write(f"  Mismatches        : {len(mismatches)}\n")
        f.write(f"  No iTunes match   : {len(no_itunes_match)}\n")
        f.write(f"  Skipped           : {len(skipped)}\n")
        f.write("=" * 72 + "\n\n")

        # ── Mismatches ────────────────────────────────────────────────────────
        if mismatches:
            mismatches.sort(key=lambda x: x["difference"], reverse=True)
            f.write("-" * 72 + "\n")
            f.write(f"  MISMATCHES  ({len(mismatches)} files exceed {tolerance}s tolerance)\n")
            f.write("-" * 72 + "\n\n")
            for m in mismatches:
                f.write(f"  File         : {m['file']}\n")
                f.write(f"  Local tag    : {m['label']}\n")
                f.write(
                    f"  Local audio  : {format_duration(m['audio_duration'])} "
                    f"({m['audio_duration']:.2f}s)\n"
                )
                f.write(
                    f"  iTunes catalog: {format_duration(m['itunes_duration'])} "
                    f"({m['itunes_duration']:.2f}s)  "
                    f"[{m['itunes_artist']} — {m['itunes_track']}]\n"
                )
                f.write(f"  Difference   : {m['difference']:.2f} seconds\n")
                f.write("\n")
        else:
            f.write("  No mismatches found! All matched files are within tolerance.\n\n")

        # ── No iTunes match ───────────────────────────────────────────────────
        if no_itunes_match:
            f.write("-" * 72 + "\n")
            f.write(f"  NO ITUNES MATCH  ({len(no_itunes_match)} files)\n")
            f.write(
                "  (Could not find a matching song in Apple's catalog.\n"
                "   These may be rare tracks, remixes, or mislabeled files.)\n"
            )
            f.write("-" * 72 + "\n\n")
            for item in no_itunes_match:
                f.write(f"  {item['label']}\n")
                f.write(
                    f"    File : {item['file']}  |  "
                    f"Duration: {format_duration(item['audio_duration'])}\n"
                )
            f.write("\n")

        # ── Skipped ───────────────────────────────────────────────────────────
        if skipped:
            f.write("-" * 72 + "\n")
            f.write(f"  SKIPPED  ({len(skipped)} files)\n")
            f.write("-" * 72 + "\n\n")
            for path, label, reason in skipped:
                f.write(f"  {label}\n")
                f.write(f"    File  : {path}\n")
                f.write(f"    Reason: {reason}\n\n")

    # ─── Summary ──────────────────────────────────────────────────────────────
    print(f"\n{'=' * 55}")
    print(f"  RESULTS")
    print(f"    OK            : {len(matched)}")
    print(f"    Mismatches    : {len(mismatches)}")
    print(f"    No iTunes match: {len(no_itunes_match)}")
    print(f"    Skipped       : {len(skipped)}")
    print(f"  Report → {output_file}")
    print(f"{'=' * 55}")


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description=(
            "Compare local MP3 file durations against Apple's iTunes catalog "
            "and report potential mismatches."
        )
    )
    parser.add_argument(
        "folder",
        help="Path to the folder containing MP3 files (scanned recursively).",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=5.0,
        help="Mismatch tolerance in seconds (default: 5).",
    )
    parser.add_argument(
        "--output",
        default="duration_mismatches.txt",
        help="Output report file (default: duration_mismatches.txt).",
    )

    args = parser.parse_args()
    check_durations(args.folder, args.tolerance, args.output)


if __name__ == "__main__":
    main()
