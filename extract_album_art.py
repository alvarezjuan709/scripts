#!/usr/bin/env python3
"""
Extract embedded album art from MP3 files sitting next to this script,
upscale to 1500px on the longest edge, and drop JPEGs into an album_art
folder in the same location. No arguments needed.

Dependencies (install once):
    python3 -m pip install --user mutagen pillow
"""

from __future__ import annotations

import re
import sys
from io import BytesIO
from pathlib import Path
from typing import Iterable, Set

try:
    from mutagen.id3 import ID3, ID3NoHeaderError
except ImportError as exc:  # pragma: no cover
    sys.exit(
        "mutagen is required to read album art. Install with "
        "`python3 -m pip install --user mutagen`"
    )

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover
    sys.exit(
        "Pillow is required to resize album art. Install with "
        "`python3 -m pip install --user pillow`"
    )

try:  # Pillow >= 9
    RESAMPLE = Image.Resampling.LANCZOS
except AttributeError:  # pragma: no cover
    RESAMPLE = Image.LANCZOS


TARGET_SIZE = 1500  # pixels on the longest edge


def gather_mp3s(folder: Path) -> Iterable[Path]:
    for mp3_path in sorted(folder.glob("*.mp3")):
        if mp3_path.is_file():
            yield mp3_path


def extract_cover_bytes(mp3_path: Path) -> bytes | None:
    """Return the first embedded album art frame (APIC/PIC) if present."""
    try:
        tags = ID3(mp3_path)
    except ID3NoHeaderError:
        return None
    except Exception as exc:  # pragma: no cover
        print(f"[warn] Failed reading tags from {mp3_path}: {exc}")
        return None

    for frame_id in ("APIC", "PIC"):
        frames = tags.getall(frame_id)
        if not frames:
            continue
        for frame in frames:
            data = getattr(frame, "data", None)
            if data:
                return bytes(data)
    return None


def to_proper_case(path: Path) -> str:
    """Convert a filename stem to Title Case, removing separators."""
    cleaned = re.sub(r"[_-]+", " ", path.stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned or "Album Art"
    return " ".join(word.capitalize() for word in cleaned.split(" "))


def ensure_unique_name(name: str, existing: Set[str]) -> str:
    candidate = name
    counter = 2
    while candidate.lower() in existing:
        candidate = f"{name} {counter}"
        counter += 1
    existing.add(candidate.lower())
    return candidate


def resize_to_target(image_bytes: bytes, target: int) -> bytes:
    """Resize image so the longest edge equals target pixels."""
    with Image.open(BytesIO(image_bytes)) as img:
        img = img.convert("RGBA")
        width, height = img.size
        longest = max(width, height)
        if longest == 0:
            raise ValueError("Embedded image has zero size.")

        scale = target / float(longest)
        new_size = (round(width * scale), round(height * scale))
        if new_size != img.size:
            img = img.resize(new_size, RESAMPLE)

        if img.mode == "RGBA":
            background = Image.new("RGB", img.size, (0, 0, 0))
            background.paste(img, mask=img.split()[3])
            img = background
        else:
            img = img.convert("RGB")

        output = BytesIO()
        img.save(output, format="JPEG", quality=95, optimize=True)
        return output.getvalue()


def main() -> None:
    script_dir = Path(__file__).resolve().parent
    output_dir = script_dir / "album_art"
    output_dir.mkdir(parents=True, exist_ok=True)

    existing_names: Set[str] = set()
    processed = 0
    written = 0

    for mp3_path in gather_mp3s(script_dir):
        processed += 1
        cover = extract_cover_bytes(mp3_path)
        if not cover:
            print(f"[skip] No album art in {mp3_path.name}")
            continue

        try:
            resized = resize_to_target(cover, TARGET_SIZE)
        except Exception as exc:
            print(f"[warn] Failed to process art from {mp3_path.name}: {exc}")
            continue

        base_name = to_proper_case(mp3_path)
        unique_name = ensure_unique_name(base_name, existing_names)
        dest = output_dir / f"{unique_name}.jpg"
        dest.write_bytes(resized)
        written += 1
        print(f"[ok] {dest}")

    print(
        f"Finished. Found album art in {written} of {processed} file(s). "
        f"Output: {output_dir}"
    )


if __name__ == "__main__":  # pragma: no cover
    main()
