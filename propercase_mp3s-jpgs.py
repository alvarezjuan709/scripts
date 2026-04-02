#!/usr/bin/env python3
"""
Rename MP3 and JPG files to proper title case.
Handles common words that should stay lowercase (a, an, the, of, etc.)
"""

import os
import sys
import re

# Words that should stay lowercase (unless first or last word)
LOWERCASE_WORDS = {
    "a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet",
    "at", "by", "in", "of", "on", "to", "up", "as", "is", "it",
    "via", "vs", "vs.", "feat", "feat.", "ft", "ft."
}

def proper_case(name: str) -> str:
    """Convert a filename stem to proper title case."""
    # Replace underscores and hyphens with spaces (preserve for later)
    # We'll work with spaces then restore separators if needed
    spaced = re.sub(r'[_]+', ' ', name)        # underscores → space
    spaced = re.sub(r'\s+', ' ', spaced).strip()

    words = spaced.split(' ')
    result = []

    for i, word in enumerate(words):
        if not word:
            continue

        lower = word.lower()
        # Always capitalize first and last word
        if i == 0 or i == len(words) - 1:
            result.append(word.capitalize())
        elif lower in LOWERCASE_WORDS:
            result.append(lower)
        else:
            result.append(word.capitalize())

    return ' '.join(result)


SUPPORTED_EXTENSIONS = {'.mp3', '.jpg', '.jpeg'}

def rename_files(directory: str = ".", dry_run: bool = False):
    """Rename all MP3 and JPG files in directory to proper title case."""
    all_files = [
        f for f in os.listdir(directory)
        if os.path.splitext(f.lower())[1] in SUPPORTED_EXTENSIONS
    ]

    if not all_files:
        print("No MP3 or JPG files found.")
        return

    renamed = 0
    skipped = 0

    # Group by extension for display
    mp3s  = [f for f in all_files if f.lower().endswith('.mp3')]
    jpgs  = [f for f in all_files if f.lower().endswith(('.jpg', '.jpeg'))]

    print(f"  Found: {len(mp3s)} MP3(s), {len(jpgs)} JPG(s)\n")

    for filename in sorted(all_files):
        stem, ext = os.path.splitext(filename)
        new_stem = proper_case(stem)
        new_filename = new_stem + ext.lower()

        if filename == new_filename:
            print(f"  unchanged : {filename}")
            skipped += 1
            continue

        old_path = os.path.join(directory, filename)
        new_path = os.path.join(directory, new_filename)

        # Avoid overwriting an existing file
        if os.path.exists(new_path) and old_path.lower() != new_path.lower():
            print(f"  SKIP (exists): {filename} → {new_filename}")
            skipped += 1
            continue

        print(f"  renaming  : {filename}")
        print(f"          → : {new_filename}")

        if not dry_run:
            os.rename(old_path, new_path)
        renamed += 1

    print(f"\n{'[DRY RUN] ' if dry_run else ''}Done. {renamed} renamed, {skipped} unchanged.")


def main():
    dry_run = "--dry-run" in sys.argv
    # If a directory is passed use it, otherwise use current directory
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    directory = args[0] if args else "."

    if not os.path.isdir(directory):
        print(f"Error: '{directory}' is not a directory.")
        sys.exit(1)

    print(f"{'[DRY RUN] ' if dry_run else ''}Renaming files in: {os.path.abspath(directory)}\n")
    rename_files(directory, dry_run=dry_run)


if __name__ == "__main__":
    main()
