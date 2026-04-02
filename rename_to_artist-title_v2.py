#!/usr/bin/env python3
"""
Rename all MP3 and M4A files in a folder according to their ID3/MP4 tags (artist and title).
New name format: "Artist - Title.ext"
"""

import os
import sys
import argparse
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3NoHeaderError
from mutagen.easymp4 import EasyMP4
from mutagen.mp4 import MP4StreamInfoError

def sanitize_filename(name):
    """
    Replace characters that are invalid in filenames with underscores.
    """
    invalid_chars = r'<>:"/\|?*'
    for ch in invalid_chars:
        name = name.replace(ch, '_')
    name = name.strip(' .')
    return name if name else "Unknown"

def get_artist_title(file_path):
    """
    Extract artist and title from an audio file using the appropriate Easy* class.
    Returns (artist, title) or (None, None) if tags are missing or unreadable.
    """
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == '.mp3':
            tags = EasyID3(file_path)
        elif ext == '.m4a':
            tags = EasyMP4(file_path)
        else:
            return None, None
    except (ID3NoHeaderError, MP4StreamInfoError, KeyError, Exception) as e:
        print(f"Error reading tags from {file_path}: {e}", file=sys.stderr)
        return None, None

    artist = tags.get('artist', [None])[0]
    title = tags.get('title', [None])[0]
    return artist, title

def main():
    parser = argparse.ArgumentParser(description="Rename MP3/M4A files by artist and title tags.")
    parser.add_argument('folder', nargs='?', default='.',
                        help='Folder containing audio files (default: current directory)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show what would be renamed without actually renaming')
    args = parser.parse_args()

    folder = args.folder
    if not os.path.isdir(folder):
        print(f"Error: {folder} is not a valid directory.", file=sys.stderr)
        sys.exit(1)

    original_dir = os.getcwd()
    os.chdir(folder)

    # Find both .mp3 and .m4a files
    audio_files = [f for f in os.listdir('.') if f.lower().endswith(('.mp3', '.m4a'))]

    if not audio_files:
        print("No MP3 or M4A files found.")
        os.chdir(original_dir)
        return

    renamed_count = 0
    skipped_count = 0

    for filename in audio_files:
        artist, title = get_artist_title(filename)
        if not artist or not title:
            print(f"Skipping {filename}: missing artist or title tag.")
            skipped_count += 1
            continue

        artist_clean = sanitize_filename(artist)
        title_clean = sanitize_filename(title)

        if not artist_clean or not title_clean:
            print(f"Skipping {filename}: artist/title became empty after sanitization.")
            skipped_count += 1
            continue

        # Preserve original extension
        ext = os.path.splitext(filename)[1]
        new_name = f"{artist_clean} - {title_clean}{ext}"

        # Handle name conflicts
        base, ext = os.path.splitext(new_name)
        counter = 1
        while os.path.exists(new_name):
            new_name = f"{base} ({counter}){ext}"
            counter += 1

        if args.dry_run:
            print(f"Would rename: {filename} -> {new_name}")
        else:
            try:
                os.rename(filename, new_name)
                print(f"Renamed: {filename} -> {new_name}")
                renamed_count += 1
            except OSError as e:
                print(f"Error renaming {filename}: {e}", file=sys.stderr)
                skipped_count += 1

    print(f"\nDone. Renamed: {renamed_count}, Skipped: {skipped_count}")
    os.chdir(original_dir)

if __name__ == "__main__":
    main()