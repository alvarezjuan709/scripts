#!/usr/bin/env python3
"""
Strip embedded JPG images from MP3 files.
The extracted image is saved with the same base name as the MP3.
Opens a Finder window to select a folder of MP3s to process.
"""

import sys
import os
import glob


def strip_jpg_from_mp3(mp3_path: str) -> list[str]:
    """
    Extract all embedded images from an MP3 file.
    Returns a list of output file paths written.
    """
    try:
        from mutagen.id3 import ID3, ID3NoHeaderError
    except ImportError:
        print("Installing mutagen...")
        os.system(f"{sys.executable} -m pip install mutagen --break-system-packages -q")
        from mutagen.id3 import ID3, ID3NoHeaderError

    if not os.path.isfile(mp3_path):
        raise FileNotFoundError(f"File not found: {mp3_path}")

    base = os.path.splitext(mp3_path)[0]

    try:
        tags = ID3(mp3_path)
    except ID3NoHeaderError:
        print(f"No ID3 tags found in: {mp3_path}")
        return []

    # APIC = Attached Picture frames
    apic_frames = [key for key in tags.keys() if key.startswith("APIC")]

    if not apic_frames:
        print(f"No embedded images found in: {mp3_path}")
        return []

    written = []
    for i, frame_key in enumerate(apic_frames):
        frame = tags[frame_key]
        mime = frame.mime.lower()

        # Determine extension from MIME type
        if "jpeg" in mime or "jpg" in mime:
            ext = ".jpg"
        elif "png" in mime:
            ext = ".png"
        elif "gif" in mime:
            ext = ".gif"
        elif "webp" in mime:
            ext = ".webp"
        else:
            ext = ".img"

        # If multiple images, append index to avoid overwriting
        if len(apic_frames) == 1:
            out_path = base + ext
        else:
            out_path = f"{base}_{i+1}{ext}"

        with open(out_path, "wb") as f:
            f.write(frame.data)

        print(f"Saved: {out_path}")
        written.append(out_path)

    return written


def pick_folder() -> str | None:
    """Open a Finder/file dialog to pick a folder. Returns path or None."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()          # hide the main tkinter window
    root.attributes("-topmost", True)  # bring dialog to front

    folder = filedialog.askdirectory(title="Select a folder of MP3 files")

    root.destroy()
    return folder if folder else None


def main():
    # If files were passed on the command line, use those
    if len(sys.argv) >= 2:
        mp3_files = sys.argv[1:]
    else:
        # Otherwise open a Finder dialog to pick a folder
        folder = pick_folder()
        if not folder:
            print("No folder selected. Exiting.")
            sys.exit(0)

        mp3_files = sorted(glob.glob(os.path.join(folder, "*.mp3")))
        if not mp3_files:
            print(f"No MP3 files found in: {folder}")
            sys.exit(0)

        print(f"Found {len(mp3_files)} MP3 file(s) in: {folder}")

    total_saved = 0
    for mp3_path in mp3_files:
        print(f"\nProcessing: {mp3_path}")
        try:
            saved = strip_jpg_from_mp3(mp3_path)
            total_saved += len(saved)
        except FileNotFoundError as e:
            print(f"Error: {e}")
        except Exception as e:
            print(f"Error processing {mp3_path}: {e}")

    print(f"\nDone. {total_saved} image(s) extracted.")


if __name__ == "__main__":
    main()
