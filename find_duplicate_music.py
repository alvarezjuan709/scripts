#!/usr/bin/env python3
"""
Duplicate Music Finder & Remover
Scans MP3/M4A files for duplicates by:
  1. Files with (1), (2), etc. in the filename (parenthesis copies)
  2. Matching ID3/M4A tags (title + artist)
  3. Fuzzy title+artist matching (90%+ similarity)

Usage:
  python3 find_duplicate_music.py [directory]
  If no directory given, scans current directory.
"""

import os
import sys
import re
import subprocess
from pathlib import Path
from collections import defaultdict

# ── Auto venv setup ───────────────────────────────────────────────────────────
VENV_DIR  = Path(__file__).parent / 'venv'
VENV_PY   = VENV_DIR / 'bin' / 'python'
DEPS      = ['mutagen', 'thefuzz', 'python-Levenshtein']

def in_venv():
    return sys.prefix != sys.base_prefix

def setup_and_relaunch():
    """Create venv, install deps, relaunch this script inside the venv."""
    if not VENV_DIR.exists():
        print("  Creating virtual environment ...")
        subprocess.check_call([sys.executable, '-m', 'venv', str(VENV_DIR)])

    pip = VENV_DIR / 'bin' / 'pip'
    print("  Installing dependencies ...")
    subprocess.check_call([str(pip), 'install', '--quiet', '--upgrade'] + DEPS)

    print("  Relaunching inside venv ...\n")
    os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)

if not in_venv():
    setup_and_relaunch()
# ─────────────────────────────────────────────────────────────────────────────

from mutagen.mp4 import MP4
from mutagen.easyid3 import EasyID3
from thefuzz import fuzz

# ── Config ───────────────────────────────────────────────────────────────────
FUZZY_THRESHOLD = 90
SUPPORTED_EXT   = {'.mp3', '.m4a'}
PAREN_RE        = re.compile(r'\s*\(\d+\)\s*$')   # trailing (1), (2), …
# ─────────────────────────────────────────────────────────────────────────────


def get_tags(filepath: Path):
    """Return (title, artist) lowercased strings, or ('', '') on failure."""
    ext = filepath.suffix.lower()
    try:
        if ext == '.mp3':
            audio  = EasyID3(filepath)
            title  = audio.get('title',  [''])[0].strip().lower()
            artist = audio.get('artist', [''])[0].strip().lower()
        elif ext == '.m4a':
            audio  = MP4(filepath)
            title  = (audio.tags.get('\xa9nam', [''])[0] or '').strip().lower()
            artist = (audio.tags.get('\xa9ART', [''])[0] or '').strip().lower()
        else:
            return '', ''
        return title, artist
    except Exception:
        return '', ''


def has_paren_suffix(name: str) -> bool:
    return bool(PAREN_RE.search(Path(name).stem))


def strip_paren(stem: str) -> str:
    return PAREN_RE.sub('', stem).strip()


def scan_music(root: Path):
    files = []
    for p in root.rglob('*'):
        if p.suffix.lower() in SUPPORTED_EXT and p.is_file():
            files.append(p)
    return sorted(files)


def find_duplicates(files):
    """
    Returns a list of duplicate groups.
    Each group = {'reason': str, 'files': [Path, ...]}
    The FIRST file in each group is the suggested KEEPER.
    """
    groups  = []
    visited = set()

    # ── Pass 1: parenthesis copies  Song (1).mp3 ────────────────────────────
    paren_map = defaultdict(list)
    for f in files:
        if has_paren_suffix(f.name):
            key = strip_paren(f.stem).lower() + f.suffix.lower()
            paren_map[key].append(f)

    for key, paren_files in paren_map.items():
        originals   = [f for f in files
                       if f.name.lower() == key and not has_paren_suffix(f.name)]
        group_files = originals + paren_files
        if len(group_files) > 1:
            for f in group_files:
                visited.add(f)
            groups.append({'reason': 'Parenthesis copy — e.g. Song (1).mp3',
                           'files': group_files})
        else:
            # paren copies with no matching original
            for f in paren_files:
                visited.add(f)
            groups.append({'reason': 'Parenthesis copy (no original found)',
                           'files': paren_files})

    # ── Pass 2: exact tag match ──────────────────────────────────────────────
    tag_map = defaultdict(list)
    for f in files:
        if f in visited:
            continue
        title, artist = get_tags(f)
        if title:
            tag_map[(title, artist)].append(f)

    for (title, artist), tag_files in tag_map.items():
        if len(tag_files) > 1:
            for f in tag_files:
                visited.add(f)
            label = f'"{title.title()}"' + (f' by {artist.title()}' if artist else '')
            groups.append({'reason': f'Exact tag match: {label}',
                           'files': tag_files})

    # ── Pass 3: fuzzy tag match ──────────────────────────────────────────────
    remaining  = [f for f in files if f not in visited]
    tag_cache  = {f: get_tags(f) for f in remaining}
    fuz_vis    = set()

    for i, f1 in enumerate(remaining):
        if f1 in fuz_vis:
            continue
        t1, a1 = tag_cache[f1]
        if not t1:
            continue
        cluster = [f1]
        for f2 in remaining[i + 1:]:
            if f2 in fuz_vis:
                continue
            t2, a2 = tag_cache[f2]
            if not t2:
                continue
            ts = fuzz.ratio(t1, t2)
            as_ = fuzz.ratio(a1, a2) if a1 and a2 else 100
            if ts >= FUZZY_THRESHOLD and as_ >= FUZZY_THRESHOLD:
                cluster.append(f2)
        if len(cluster) > 1:
            for f in cluster:
                fuz_vis.add(f)
                visited.add(f)
            groups.append({'reason': f'Fuzzy tag match (>={FUZZY_THRESHOLD}%): "{t1.title()}"',
                           'files': cluster})

    return groups


def print_groups(groups):
    if not groups:
        print("\n  No duplicates found!")
        return

    total_dupes = sum(len(g['files']) - 1 for g in groups)
    print(f"\n{'='*70}")
    print(f"  {len(groups)} duplicate group(s) found  |  {total_dupes} file(s) flagged for deletion")
    print(f"{'='*70}")

    for idx, g in enumerate(groups, 1):
        print(f"\n  [{idx}]  {g['reason']}")
        for i, f in enumerate(g['files']):
            marker   = 'KEEP  ' if i == 0 else 'DELETE'
            size_kb  = f.stat().st_size // 1024
            title, artist = get_tags(f)
            tag_info = f'{title.title()} — {artist.title()}' if title else '(no tags)'
            print(f"        {marker}  {f.name}  [{size_kb} KB]")
            print(f"               {tag_info}")
            print(f"               {f.parent}")

    print(f"\n{'='*70}\n")


def confirm_and_delete(groups):
    to_delete = []
    for g in groups:
        to_delete.extend(g['files'][1:])

    if not to_delete:
        return

    print(f"  {len(to_delete)} file(s) will be permanently deleted.")
    answer = input("  Type  DELETE  (all caps) to confirm, or anything else to cancel: ").strip()

    if answer == 'DELETE':
        errors = []
        for f in to_delete:
            try:
                f.unlink()
                print(f"  Deleted: {f.name}")
            except Exception as e:
                errors.append((f, e))
                print(f"  Could not delete {f.name}: {e}")
        print(f"\n  Done. {len(to_delete) - len(errors)} file(s) deleted.")
        if errors:
            print(f"  {len(errors)} file(s) failed (see above).")
    else:
        print("\n  Cancelled. Nothing was deleted.")


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('.')
    if not root.exists():
        print(f"Directory not found: {root}")
        sys.exit(1)

    print(f"\n  Scanning: {root.resolve()}")
    files = scan_music(root)
    print(f"  Found {len(files)} audio file(s) ...")

    groups = find_duplicates(files)
    print_groups(groups)

    if groups:
        confirm_and_delete(groups)


if __name__ == '__main__':
    main()
