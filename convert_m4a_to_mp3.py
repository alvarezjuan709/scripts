#!/usr/bin/env python3
"""Convert all .m4a files in the script's directory to .mp3, saving them in an MP3/ subfolder."""

import os
import subprocess
import sys
from pathlib import Path


def main():
    script_dir = Path(__file__).resolve().parent
    output_dir = script_dir / "MP3"
    output_dir.mkdir(exist_ok=True)

    m4a_files = sorted(script_dir.glob("*.m4a"))

    if not m4a_files:
        print("No .m4a files found in", script_dir)
        sys.exit(0)

    # Check that ffmpeg is available
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except FileNotFoundError:
        print("Error: ffmpeg is not installed or not on PATH.")
        print("Install it with:  brew install ffmpeg  (macOS)  |  sudo apt install ffmpeg  (Linux)")
        sys.exit(1)

    print(f"Found {len(m4a_files)} .m4a file(s). Converting...\n")

    for m4a in m4a_files:
        mp3 = output_dir / m4a.with_suffix(".mp3").name
        print(f"  {m4a.name}  →  MP3/{mp3.name}")

        result = subprocess.run(
            [
                "ffmpeg", "-y",          # overwrite without asking
                "-i", str(m4a),          # input file
                "-codec:a", "libmp3lame",# mp3 encoder
                "-q:a", "2",             # VBR quality (~190 kbps, near-transparent)
                str(mp3),
            ],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            print(f"    ✗ Failed: {result.stderr.splitlines()[-1] if result.stderr else 'unknown error'}")
        else:
            print("    ✓ Done")

    print("\nAll conversions finished. MP3 files are in:", output_dir)


if __name__ == "__main__":
    main()
