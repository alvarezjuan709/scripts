#!/usr/bin/env python3
"""
Video Maker — All-in-one tool for batch converting MP3 + JPG → 1080p MP4

Usage:
    GUI mode (default):     python3 video_maker.py
    Single file:            python3 video_maker.py song.mp3 cover.jpg [output.mp4]
    Batch folder:           python3 video_maker.py --batch input_dir [output_dir]
    Install & launch:       python3 video_maker.py --setup

Requires: ffmpeg (brew install ffmpeg)
Python deps (auto-installed): customtkinter, Pillow, pygame
"""

import os
import sys
import subprocess
import threading
import re
import shutil
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
from difflib import SequenceMatcher


# ══════════════════════════════════════════════════════════════════════════════
#  SETUP — auto-install Python dependencies into a venv
# ══════════════════════════════════════════════════════════════════════════════

REQUIRED_PACKAGES = ["customtkinter", "Pillow"]
OPTIONAL_PACKAGES = ["pygame"]


def ensure_deps():
    """Check if deps are available; if not, create a venv and re-launch."""
    try:
        import customtkinter
        from PIL import Image
        return
    except ImportError:
        pass

    script_dir = Path(__file__).resolve().parent
    venv_dir = script_dir / ".venv"

    if not venv_dir.exists():
        print("Creating virtual environment...")
        subprocess.check_call([sys.executable, "-m", "venv", str(venv_dir)])

    venv_python = str(venv_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python3"))

    print("Installing dependencies...")
    subprocess.check_call([venv_python, "-m", "pip", "install", "--quiet"] + REQUIRED_PACKAGES)
    for pkg in OPTIONAL_PACKAGES:
        subprocess.call([venv_python, "-m", "pip", "install", "--quiet", pkg],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    print("Launching...")
    os.execv(venv_python, [venv_python, __file__] + sys.argv[1:])


# ══════════════════════════════════════════════════════════════════════════════
#  FFMPEG CORE
# ══════════════════════════════════════════════════════════════════════════════

FFMPEG_FILTER = (
    "[0:v]scale=-2:1080:flags=lanczos,"
    "scale='min(1920,iw)':1080:flags=lanczos,"
    "pad=1920:1080:(1920-iw)/2:(1080-ih)/2:black,"
    "format=yuv420p[v]"
)


def check_ffmpeg():
    if not shutil.which("ffmpeg"):
        print("Error: ffmpeg not found. Install with: brew install ffmpeg")
        sys.exit(1)


def get_mp3_duration(path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=10
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def make_video(audio, image, output, progress_cb=None):
    """Create a single 1080p video. Returns True on success."""
    duration = get_mp3_duration(audio)
    cmd = [
        "ffmpeg", "-y", "-loop", "1",
        "-i", str(image), "-i", str(audio),
        "-filter_complex", FFMPEG_FILTER,
        "-map", "[v]", "-map", "1:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-tune", "stillimage",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        str(output)
    ]
    try:
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, stdout=subprocess.PIPE,
                                universal_newlines=True)
        for line in proc.stderr:
            if progress_cb and duration > 0:
                match = re.search(r"time=(\d+):(\d+):(\d+\.\d+)", line)
                if match:
                    h, m, s = match.groups()
                    cur = int(h) * 3600 + int(m) * 60 + float(s)
                    progress_cb(min(int(cur / duration * 100), 99))
        proc.wait()
        return proc.returncode == 0
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════════════════
#  MATCHING ENGINE — fuzzy match MP3 ↔ image filenames
# ══════════════════════════════════════════════════════════════════════════════

def _normalize(name):
    """Lowercase, strip common junk, collapse whitespace."""
    s = name.lower()
    # Remove common tags/prefixes in parentheses or brackets
    s = re.sub(r'\(.*?\)|\[.*?\]', ' ', s)
    # Replace separators with spaces
    s = re.sub(r'[-_\.]+', ' ', s)
    # Collapse whitespace
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def _similarity(a, b):
    """Return 0-1 similarity between two strings."""
    na, nb = _normalize(a), _normalize(b)
    # Exact normalized match
    if na == nb:
        return 1.0
    # Check if one contains the other
    if na in nb or nb in na:
        shorter = min(len(na), len(nb))
        longer = max(len(na), len(nb))
        return 0.85 + 0.15 * (shorter / longer) if longer > 0 else 0.85
    # SequenceMatcher ratio
    return SequenceMatcher(None, na, nb).ratio()


def auto_match(mp3s, images):
    """
    Match MP3 files to images by filename similarity.

    Returns dict: {mp3_path: image_path or None}

    Strategy:
    1. Exact stem match (song.mp3 ↔ song.jpg) — always wins
    2. Fuzzy match above threshold — best available pair wins
    3. If only one image provided, it becomes the fallback for all unmatched
    """
    matches = {mp3: None for mp3 in mp3s}
    if not images:
        return matches

    available_imgs = list(images)
    unmatched_mp3s = list(mp3s)

    # Pass 1: exact stem matches (case-insensitive)
    for mp3 in list(unmatched_mp3s):
        for img in list(available_imgs):
            if mp3.stem.lower() == img.stem.lower():
                matches[mp3] = img
                unmatched_mp3s.remove(mp3)
                available_imgs.remove(img)
                break

    # Pass 2: fuzzy matches (greedy best-first)
    THRESHOLD = 0.55
    if unmatched_mp3s and available_imgs:
        pairs = []
        for mp3 in unmatched_mp3s:
            for img in available_imgs:
                score = _similarity(mp3.stem, img.stem)
                if score >= THRESHOLD:
                    pairs.append((score, mp3, img))
        pairs.sort(key=lambda x: -x[0])  # best first
        used_mp3 = set()
        used_img = set()
        for score, mp3, img in pairs:
            if mp3 in used_mp3 or img in used_img:
                continue
            matches[mp3] = img
            used_mp3.add(mp3)
            used_img.add(img)
        unmatched_mp3s = [m for m in unmatched_mp3s if m not in used_mp3]

    # Pass 3: if there's exactly one image total, use it as fallback for all
    if len(images) == 1:
        fallback = images[0]
        for mp3 in unmatched_mp3s:
            matches[mp3] = fallback

    return matches


# ══════════════════════════════════════════════════════════════════════════════
#  CLI MODE
# ══════════════════════════════════════════════════════════════════════════════

def cli_single(audio, image, output=None):
    check_ffmpeg()
    audio, image = Path(audio), Path(image)
    output = Path(output) if output else audio.with_suffix(".mp4")
    if not audio.exists(): print(f"Error: {audio} not found"); sys.exit(1)
    if not image.exists(): print(f"Error: {image} not found"); sys.exit(1)
    print(f"  Audio: {audio}\n  Image: {image}\n  Output: {output}")
    def show(pct):
        bar = "█" * (pct // 2) + "░" * (50 - pct // 2)
        print(f"\r  [{bar}] {pct}%", end="", flush=True)
    ok = make_video(audio, image, output, progress_cb=show)
    print(f"\n{'Done!' if ok else 'Failed.'}")
    sys.exit(0 if ok else 1)


def cli_batch(input_dir, output_dir=None):
    check_ffmpeg()
    input_dir = Path(input_dir)
    output_dir = Path(output_dir) if output_dir else input_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    mp3s = sorted(input_dir.glob("*.mp3"))
    if not mp3s: print(f"No MP3 files found in {input_dir}"); sys.exit(1)
    images = list(input_dir.glob("*.jpg")) + list(input_dir.glob("*.jpeg")) + list(input_dir.glob("*.png"))
    matches = auto_match(mp3s, images)
    success = fail = skip = 0
    for mp3 in mp3s:
        out = output_dir / f"{mp3.stem}.mp4"
        if out.exists(): print(f"SKIP (exists): {mp3.stem}"); skip += 1; continue
        img = matches.get(mp3)
        if not img: print(f"SKIP (no image): {mp3.stem}"); skip += 1; continue
        print(f"Converting: {mp3.stem} + {img.name}")
        ok = make_video(mp3, img, out)
        if ok: success += 1; print("  Done!")
        else: fail += 1; print("  Failed")
    print(f"\n=== {success} created, {skip} skipped, {fail} failed ===")
    sys.exit(0 if fail == 0 else 1)


# ══════════════════════════════════════════════════════════════════════════════
#  AUDIO PREVIEW
# ══════════════════════════════════════════════════════════════════════════════

HAS_PYGAME = False
HAS_AFPLAY = False

def init_audio():
    global HAS_PYGAME, HAS_AFPLAY
    try:
        import pygame; pygame.mixer.init(); HAS_PYGAME = True
    except Exception: pass
    if not HAS_PYGAME and shutil.which("afplay"): HAS_AFPLAY = True


# ══════════════════════════════════════════════════════════════════════════════
#  GUI
# ══════════════════════════════════════════════════════════════════════════════

def run_gui():
    import customtkinter as ctk
    from PIL import Image

    init_audio()
    HAS_AUDIO = HAS_PYGAME or HAS_AFPLAY

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")

    # Theme constants
    AC, AC2, PUR = "#FF6B35", "#FF8255", "#BF5AF2"
    OK, ERR = "#30D158", "#FF453A"
    BW, BC, BI = "#1E1E20", "#2C2C30", "#37373C"
    T1, T2, T3, BD = "#F5F5F7", "#98989D", "#636366", "#2A2A2E"
    WARN = "#FFD60A"

    def fmt_t(s): return f"{int(s)//60}:{int(s)%60:02d}"
    def fmt_sz(b): return f"{b/1024/1024:.1f} MB"

    class App(ctk.CTk):
        def __init__(self):
            super().__init__()
            self.title("Video Maker")
            self.geometry("780x660")
            self.minsize(420, 450)
            self.configure(fg_color=BW)

            self.mp3s: list[Path] = []
            self.images: list[Path] = []              # multiple cover images
            self.matches: dict[Path, Path|None] = {}  # mp3 → image mapping
            self.playing = False
            self.audio_file = None
            self.audio_dur = 0.0
            self.poll_id = None
            self.audio_t0 = 0.0
            self.afplay_proc = None
            self.export_items = []
            self._last_layout = None
            self._confirm_row_widgets = []

            # Title bar
            b = ctk.CTkFrame(self, height=48, fg_color="#26262A", corner_radius=0)
            b.pack(fill="x"); b.pack_propagate(False)
            ctk.CTkLabel(b, text="Video Maker", text_color=T2,
                         font=ctk.CTkFont(size=13, weight="bold")).pack(expand=True)

            self.box = ctk.CTkFrame(self, fg_color="transparent")
            self.box.pack(fill="both", expand=True, padx=20, pady=(0,20))
            self.screens = {}
            self._s_select(); self._s_confirm(); self._s_export()
            self._show("select")
            self.bind("<Configure>", self._on_resize)

        def _show(self, name):
            for f in self.screens.values(): f.pack_forget()
            self.screens[name].pack(fill="both", expand=True)
            self._current_screen = name

        def _on_resize(self, event=None):
            if event and event.widget is not self:
                return
            w = self.winfo_width()
            narrow = w < 580
            mode = "narrow" if narrow else "wide"
            if mode != self._last_layout:
                self._last_layout = mode
                try:
                    self.z_mp3.grid_forget()
                    self.z_img.grid_forget()
                except Exception:
                    pass
                if narrow:
                    self._zone_row.columnconfigure(0, weight=1)
                    self._zone_row.columnconfigure(1, weight=0)
                    self.z_mp3.configure(height=140)
                    self.z_img.configure(height=140)
                    self.z_mp3.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0,6))
                    self.z_img.grid(row=1, column=0, sticky="nsew", padx=0, pady=(6,0))
                else:
                    self._zone_row.columnconfigure(0, weight=1)
                    self._zone_row.columnconfigure(1, weight=1)
                    self.z_mp3.configure(height=200)
                    self.z_img.configure(height=200)
                    self.z_mp3.grid(row=0, column=0, sticky="nsew", padx=(0,8))
                    self.z_img.grid(row=0, column=1, sticky="nsew", padx=(8,0))

        def _zone(self, parent, icon, label, sub, color, cmd):
            z = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=16,
                             border_width=2, border_color=BD, height=200)
            z.pack_propagate(False)
            inner = ctk.CTkFrame(z, fg_color="transparent")
            inner.place(relx=0.5, rely=0.5, anchor="center")
            ibg = ctk.CTkFrame(inner, width=56, height=56, corner_radius=14, fg_color=color)
            ibg.pack(); ibg.pack_propagate(False)
            il = ctk.CTkLabel(ibg, text=icon, font=ctk.CTkFont(size=24), text_color="#fff")
            il.place(relx=0.5, rely=0.5, anchor="center")
            ll = ctk.CTkLabel(inner, text=label, font=ctk.CTkFont(size=15, weight="bold"), text_color=T1)
            ll.pack(pady=(10,2))
            sl = ctk.CTkLabel(inner, text=sub, font=ctk.CTkFont(size=12), text_color=T2)
            sl.pack()
            ctk.CTkButton(inner, text="Browse Files", height=30, corner_radius=8,
                          font=ctk.CTkFont(size=12, weight="bold"), fg_color=color,
                          hover_color=color, text_color="#fff", command=cmd, width=120).pack(pady=(10,0))
            z.bind("<Button-1>", lambda e: cmd())
            z._il, z._ll, z._sl = il, ll, sl
            return z

        # ── SELECT ──
        def _s_select(self):
            f = ctk.CTkFrame(self.box, fg_color="transparent"); self.screens["select"] = f
            ctk.CTkLabel(f, text="New Export", font=ctk.CTkFont(size=24, weight="bold"),
                         text_color=T1, anchor="w").pack(fill="x", pady=(16,2))
            ctk.CTkLabel(f, text="Select audio files and cover images. Matching filenames pair automatically.",
                         font=ctk.CTkFont(size=14), text_color=T2, anchor="w",
                         wraplength=700).pack(fill="x", pady=(0,20))
            row = ctk.CTkFrame(f, fg_color="transparent"); row.pack(fill="both", expand=True, pady=(0,12))
            self._zone_row = row
            row.columnconfigure(0, weight=1); row.columnconfigure(1, weight=1)
            row.rowconfigure(0, weight=1); row.rowconfigure(1, weight=1)
            self.z_mp3 = self._zone(row, "♫", "Audio Files", "Select MP3 files", AC, self._pick_mp3)
            self.z_mp3.grid(row=0, column=0, sticky="nsew", padx=(0,8))
            self.z_img = self._zone(row, "⬜", "Cover Images", "Select JPG / PNG files", PUR, self._pick_imgs)
            self.z_img.grid(row=0, column=1, sticky="nsew", padx=(8,0))
            self.flist = ctk.CTkScrollableFrame(f, height=120, fg_color=BC, corner_radius=12,
                                                border_width=1, border_color=BD)
            self.go_btn = ctk.CTkButton(f, text="Review & Export", height=48, corner_radius=10,
                                        font=ctk.CTkFont(size=15, weight="bold"), fg_color=BI,
                                        text_color=T3, hover=False, command=self._to_confirm, state="disabled")
            self.go_btn.pack(fill="x", side="bottom", pady=(12,0))

        def _pick_mp3(self):
            for f in filedialog.askopenfilenames(title="Select MP3 Files",
                                                 filetypes=[("MP3","*.mp3"),("All","*.*")]):
                p = Path(f)
                if p not in self.mp3s: self.mp3s.append(p)
            self._refresh()

        def _pick_imgs(self):
            for f in filedialog.askopenfilenames(title="Select Cover Images",
                                                  filetypes=[("Images","*.jpg *.jpeg *.png"),("All","*.*")]):
                p = Path(f)
                if p not in self.images: self.images.append(p)
            self._refresh_imgs()
            self._ready()

        def _refresh_imgs(self):
            n = len(self.images)
            if n > 0:
                self.z_img._il.configure(text=str(n), font=ctk.CTkFont(size=20, weight="bold"))
                self.z_img._ll.configure(text=f"{n} image{'s' if n>1 else ''} selected")
                self.z_img._sl.configure(text="Click to add more")
                self.z_img.configure(border_color=PUR)
            else:
                self.z_img._il.configure(text="⬜", font=ctk.CTkFont(size=24))
                self.z_img._ll.configure(text="Cover Images")
                self.z_img._sl.configure(text="Select JPG / PNG files")
                self.z_img.configure(border_color=BD)

        def _refresh(self):
            if self.mp3s:
                self.flist.pack(fill="x", pady=(0,0))
                for w in self.flist.winfo_children(): w.destroy()
                for f in self.mp3s:
                    r = ctk.CTkFrame(self.flist, fg_color="transparent", height=32)
                    r.pack(fill="x", padx=4, pady=1); r.pack_propagate(False)
                    ctk.CTkLabel(r, text="♫", font=ctk.CTkFont(size=12), text_color=AC,
                                 width=20).pack(side="left", padx=(8,4))
                    ctk.CTkLabel(r, text=f.name, font=ctk.CTkFont(size=13), text_color=T1,
                                 anchor="w").pack(side="left", fill="x", expand=True)
                    ctk.CTkLabel(r, text=fmt_sz(f.stat().st_size), font=ctk.CTkFont(size=11),
                                 text_color=T3).pack(side="right", padx=(0,4))
                    ctk.CTkButton(r, text="×", width=24, height=24, corner_radius=12,
                                  font=ctk.CTkFont(size=14), fg_color="transparent",
                                  hover_color=BI, text_color=T3,
                                  command=lambda p=f: (self.mp3s.remove(p), self._refresh())
                                  ).pack(side="right", padx=(0,4))
                n = len(self.mp3s)
                self.z_mp3._il.configure(text=str(n), font=ctk.CTkFont(size=20, weight="bold"))
                self.z_mp3._ll.configure(text=f"{n} track{'s' if n>1 else ''} selected")
                self.z_mp3._sl.configure(text="Click to add more")
                self.z_mp3.configure(border_color=AC)
            else:
                self.flist.pack_forget()
                self.z_mp3._il.configure(text="♫", font=ctk.CTkFont(size=24))
                self.z_mp3._ll.configure(text="Audio Files")
                self.z_mp3._sl.configure(text="Select MP3 files")
                self.z_mp3.configure(border_color=BD)
            self._ready()

        def _ready(self):
            ok = len(self.mp3s) > 0 and len(self.images) > 0
            self.go_btn.configure(state="normal" if ok else "disabled",
                                  fg_color=AC if ok else BI,
                                  hover_color=AC2 if ok else BI,
                                  text_color="#fff" if ok else T3)

        # ── CONFIRM ──
        def _s_confirm(self):
            f = ctk.CTkFrame(self.box, fg_color="transparent"); self.screens["confirm"] = f
            top = ctk.CTkFrame(f, fg_color="transparent"); top.pack(fill="x", pady=(16,12))
            ctk.CTkButton(top, text="← Back", width=80, height=32, corner_radius=8,
                          font=ctk.CTkFont(size=13), fg_color=BI, hover_color=BC,
                          text_color=T2, command=lambda: self._show("select")).pack(side="left")
            ctk.CTkLabel(top, text="Confirm Export", font=ctk.CTkFont(size=22, weight="bold"),
                         text_color=T1).pack(side="left", padx=12)

            # Match summary label
            self._match_summary = ctk.CTkLabel(f, text="", font=ctk.CTkFont(size=13),
                                                text_color=T2, anchor="w")
            self._match_summary.pack(fill="x", pady=(0,8))

            # Specs bar
            sb = ctk.CTkFrame(f, fg_color=BI, corner_radius=10, height=36)
            sb.pack(fill="x", pady=(0,10)); sb.pack_propagate(False)
            si = ctk.CTkFrame(sb, fg_color="transparent")
            si.place(relx=0.5, rely=0.5, anchor="center")
            for l,v in [("Format","MP4 H.264"),("Audio","AAC 192k"),("Res","1920×1080")]:
                ctk.CTkLabel(si, text=f"{l} ", font=ctk.CTkFont(size=12),
                             text_color=T3).pack(side="left")
                ctk.CTkLabel(si, text=v, font=ctk.CTkFont(size=12, weight="bold"),
                             text_color=T1).pack(side="left", padx=(0,16))

            # Pair list header
            hdr = ctk.CTkFrame(f, fg_color="transparent", height=24)
            hdr.pack(fill="x", pady=(0,4)); hdr.pack_propagate(False)
            ctk.CTkLabel(hdr, text="TRACK → IMAGE PAIRINGS",
                         font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=T3).pack(side="left")

            # Scrollable pair list
            self._pair_list = ctk.CTkScrollableFrame(f, fg_color="transparent")
            self._pair_list.pack(fill="both", expand=True, pady=(0,8))

            # Audio preview
            asec = ctk.CTkFrame(f, fg_color="transparent"); asec.pack(fill="x", pady=(0,8))
            ctk.CTkLabel(asec, text="PREVIEW AUDIO", font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=T3).pack(anchor="w", pady=(0,6))
            ab = ctk.CTkFrame(asec, fg_color=BI, corner_radius=12, height=56)
            ab.pack(fill="x"); ab.pack_propagate(False)
            self.play_btn = ctk.CTkButton(ab, text="▶", width=36, height=36, corner_radius=18,
                                          font=ctk.CTkFont(size=14), fg_color=AC,
                                          hover_color=AC2, text_color="#fff", command=self._toggle)
            self.play_btn.pack(side="left", padx=(10,8), pady=10)
            amid = ctk.CTkFrame(ab, fg_color="transparent")
            amid.pack(side="left", fill="both", expand=True, pady=10)
            self.a_name = ctk.CTkLabel(amid, text="", font=ctk.CTkFont(size=13, weight="bold"),
                                       text_color=T1, anchor="w"); self.a_name.pack(fill="x")
            self.a_bg = ctk.CTkFrame(amid, fg_color="#333336", height=4, corner_radius=2)
            self.a_bg.pack(fill="x", pady=(6,0))
            self.a_fill = ctk.CTkFrame(self.a_bg, fg_color=AC, height=4, corner_radius=2, width=0)
            self.a_fill.place(x=0, y=0, relheight=1)
            self.a_time = ctk.CTkLabel(ab, text="0:00 / 0:00", font=ctk.CTkFont(size=11),
                                       text_color=T2)
            self.a_time.pack(side="right", padx=(8,14))

            # Export button (pinned to bottom)
            self.exp_btn = ctk.CTkButton(f, text="Export", height=48, corner_radius=10,
                                         font=ctk.CTkFont(size=15, weight="bold"), fg_color=AC,
                                         hover_color=AC2, text_color="#fff", command=self._start_export)
            self.exp_btn.pack(fill="x", side="bottom", pady=(8,0))

        def _to_confirm(self):
            self._stop_audio()

            # Run auto-matching
            self.matches = auto_match(self.mp3s, self.images)

            # Build the pair list UI
            for w in self._pair_list.winfo_children(): w.destroy()
            self._confirm_row_widgets = []

            matched_count = sum(1 for v in self.matches.values() if v is not None)
            unmatched_count = len(self.mp3s) - matched_count
            summary = f"{matched_count} of {len(self.mp3s)} tracks matched"
            if unmatched_count > 0:
                summary += f"  •  {unmatched_count} unmatched"
            self._match_summary.configure(text=summary)

            for mp3 in self.mp3s:
                img = self.matches.get(mp3)
                row = ctk.CTkFrame(self._pair_list, fg_color=BC, corner_radius=10,
                                   height=52, border_width=1, border_color=BD)
                row.pack(fill="x", pady=3); row.pack_propagate(False)

                # Status icon
                if img:
                    icon_text, icon_color = "✓", OK
                else:
                    icon_text, icon_color = "?", WARN
                sl = ctk.CTkLabel(row, text=icon_text, font=ctk.CTkFont(size=14, weight="bold"),
                                  width=28, text_color=icon_color)
                sl.pack(side="left", padx=(10,4))

                # Track name + matched image
                info = ctk.CTkFrame(row, fg_color="transparent")
                info.pack(side="left", fill="both", expand=True, pady=6)
                ctk.CTkLabel(info, text=mp3.stem, font=ctk.CTkFont(size=13, weight="bold"),
                             text_color=T1, anchor="w").pack(fill="x")
                img_name = img.name if img else "No match — click Change to assign"
                img_color = T2 if img else WARN
                il = ctk.CTkLabel(info, text=f"→ {img_name}", font=ctk.CTkFont(size=11),
                                  text_color=img_color, anchor="w")
                il.pack(fill="x")

                # Change button
                ctk.CTkButton(row, text="Change", width=64, height=28, corner_radius=8,
                              font=ctk.CTkFont(size=11, weight="bold"), fg_color=BI,
                              hover_color=BD, text_color=T2,
                              command=lambda m=mp3: self._reassign(m)
                              ).pack(side="right", padx=(4,10), pady=10)

                self._confirm_row_widgets.append({
                    "mp3": mp3, "row": row, "sl": sl, "il": il
                })

            n = len(self.mp3s)
            can_export = matched_count > 0
            self.exp_btn.configure(
                text=f"Export {matched_count} Video{'s' if matched_count != 1 else ''}",
                state="normal" if can_export else "disabled",
                fg_color=AC if can_export else BI,
                text_color="#fff" if can_export else T3
            )

            if self.mp3s:
                self.audio_file = self.mp3s[0]
                self.a_name.configure(text=self.audio_file.name)
                self.audio_dur = get_mp3_duration(self.audio_file)
                self.a_time.configure(text=f"0:00 / {fmt_t(self.audio_dur)}")
                self.a_fill.place(x=0, y=0, relheight=1, relwidth=0)
            self._show("confirm")

        def _reassign(self, mp3):
            """Let user pick a different image for a specific track."""
            f = filedialog.askopenfilename(
                title=f"Select image for: {mp3.stem}",
                filetypes=[("Images","*.jpg *.jpeg *.png"),("All","*.*")]
            )
            if not f:
                return
            img = Path(f)
            if img not in self.images:
                self.images.append(img)
            self.matches[mp3] = img
            # Update the row widget
            for rw in self._confirm_row_widgets:
                if rw["mp3"] == mp3:
                    rw["sl"].configure(text="✓", text_color=OK)
                    rw["il"].configure(text=f"→ {img.name}", text_color=T2)
                    break
            self._update_confirm_summary()

        def _update_confirm_summary(self):
            matched_count = sum(1 for v in self.matches.values() if v is not None)
            unmatched_count = len(self.mp3s) - matched_count
            summary = f"{matched_count} of {len(self.mp3s)} tracks matched"
            if unmatched_count > 0:
                summary += f"  •  {unmatched_count} unmatched"
            self._match_summary.configure(text=summary)
            self.exp_btn.configure(
                text=f"Export {matched_count} Video{'s' if matched_count != 1 else ''}",
                state="normal" if matched_count > 0 else "disabled",
                fg_color=AC if matched_count > 0 else BI,
                text_color="#fff" if matched_count > 0 else T3
            )

        # Audio
        def _toggle(self):
            if not HAS_AUDIO or not self.audio_file: return
            self._stop_audio() if self.playing else self._play()

        def _play(self):
            try:
                if HAS_PYGAME:
                    import pygame; pygame.mixer.music.load(str(self.audio_file)); pygame.mixer.music.play()
                elif HAS_AFPLAY:
                    if self.afplay_proc and self.afplay_proc.poll() is None: self.afplay_proc.kill()
                    self.afplay_proc = subprocess.Popen(["afplay", str(self.audio_file)],
                                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.playing = True; self.audio_t0 = time.time()
                self.play_btn.configure(text="⏸"); self._poll()
            except Exception: pass

        def _stop_audio(self):
            if HAS_PYGAME:
                try: import pygame; pygame.mixer.music.stop()
                except Exception: pass
            if self.afplay_proc and self.afplay_proc.poll() is None:
                try: self.afplay_proc.kill()
                except Exception: pass
                self.afplay_proc = None
            self.playing = False; self.play_btn.configure(text="▶")
            if self.poll_id: self.after_cancel(self.poll_id); self.poll_id = None

        def _poll(self):
            if not self.playing: return
            alive = False
            if HAS_PYGAME:
                import pygame; alive = pygame.mixer.music.get_busy()
            elif HAS_AFPLAY and self.afplay_proc:
                alive = self.afplay_proc.poll() is None
            if not alive:
                self._stop_audio()
                self.a_fill.place(x=0, y=0, relheight=1, relwidth=0)
                self.a_time.configure(text=f"0:00 / {fmt_t(self.audio_dur)}"); return
            pos = time.time() - self.audio_t0
            if self.audio_dur > 0:
                pct = min(pos/self.audio_dur, 1.0)
                self.a_fill.place(x=0, y=0, relheight=1, relwidth=pct)
                self.a_time.configure(text=f"{fmt_t(pos)} / {fmt_t(self.audio_dur)}")
            self.poll_id = self.after(200, self._poll)

        # ── EXPORT ──
        def _s_export(self):
            f = ctk.CTkFrame(self.box, fg_color="transparent"); self.screens["export"] = f
            top = ctk.CTkFrame(f, fg_color="transparent"); top.pack(fill="x", pady=(16,4))
            self.ex_t = ctk.CTkLabel(top, text="Exporting...", font=ctk.CTkFont(size=22, weight="bold"),
                                     text_color=T1); self.ex_t.pack(anchor="w")
            self.ex_s = ctk.CTkLabel(top, text="", font=ctk.CTkFont(size=13), text_color=T2)
            self.ex_s.pack(anchor="w", pady=(2,0))
            obg = ctk.CTkFrame(f, fg_color=BD, height=6, corner_radius=3); obg.pack(fill="x", pady=(16,16))
            self.o_fill = ctk.CTkFrame(obg, fg_color=AC, height=6, corner_radius=3, width=0)
            self.o_fill.place(x=0,y=0,relheight=1,relwidth=0)
            self.ex_list = ctk.CTkScrollableFrame(f, fg_color="transparent")
            self.ex_list.pack(fill="both", expand=True)
            self.new_btn = ctk.CTkButton(f, text="New Export", height=48, corner_radius=10,
                                         font=ctk.CTkFont(size=14, weight="bold"), fg_color=BI,
                                         hover_color=BC, text_color=T1, command=self._reset)

        def _start_export(self):
            self._stop_audio(); self._show("export"); self.new_btn.pack_forget()

            # Filter to only matched tracks
            export_pairs = [(mp3, img) for mp3, img in self.matches.items() if img is not None]
            if not export_pairs:
                self._show("confirm"); return

            out_dir = filedialog.askdirectory(title="Choose Output Folder")
            if not out_dir: self._show("confirm"); return

            # Check for existing files
            existing = [mp3.stem + ".mp4" for mp3, _ in export_pairs
                        if (Path(out_dir) / (mp3.stem + ".mp4")).exists()]
            if existing:
                names = "\n".join(existing[:10])
                if len(existing) > 10:
                    names += f"\n...and {len(existing) - 10} more"
                if not messagebox.askyesno(
                    "Overwrite Files?",
                    f"The following {len(existing)} file{'s' if len(existing)>1 else ''} "
                    f"already exist{'s' if len(existing)==1 else ''} in the output folder:\n\n"
                    f"{names}\n\nOverwrite?",
                    icon="warning"
                ):
                    self._show("confirm"); return

            self.export_items = []
            for w in self.ex_list.winfo_children(): w.destroy()
            for mp3, img in export_pairs:
                name = mp3.stem + ".mp4"
                row = ctk.CTkFrame(self.ex_list, fg_color=BC, corner_radius=10,
                                   height=48, border_width=1, border_color=BD)
                row.pack(fill="x", pady=4); row.pack_propagate(False)
                sl = ctk.CTkLabel(row, text="⏳", font=ctk.CTkFont(size=14), width=30, text_color=T3)
                sl.pack(side="left", padx=(12,4))
                ctk.CTkLabel(row, text=name, font=ctk.CTkFont(size=13, weight="bold"),
                             text_color=T1, anchor="w").pack(side="left", fill="x", expand=True)
                pl = ctk.CTkLabel(row, text="Queued", font=ctk.CTkFont(size=11, weight="bold"),
                                  text_color=T2); pl.pack(side="right", padx=(4,12))
                pbg = ctk.CTkFrame(row, fg_color=BD, height=3, corner_radius=2)
                pfl = ctk.CTkFrame(pbg, fg_color=AC, height=3, corner_radius=2, width=0)
                self.export_items.append({"mp3":mp3, "img":img, "out":Path(out_dir)/name,
                                          "row":row, "sl":sl, "pl":pl, "pbg":pbg, "pfl":pfl,
                                          "st":"queued"})
            self._hdr()
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self):
            for it in self.export_items:
                self.after(0, lambda i=it: self._mark(i, "proc"))
                def cb(pct, i=it):
                    self.after(0, lambda: (i["pl"].configure(text=f"{pct}%"),
                                           i["pfl"].place(x=0,y=0,relheight=1,relwidth=pct/100)))
                ok = make_video(it["mp3"], it["img"], it["out"], progress_cb=cb)
                self.after(0, lambda i=it, s=ok: self._mark(i, "done" if s else "err"))
                self.after(0, self._hdr)
            self.after(0, self._done)

        def _mark(self, it, st):
            it["st"] = st
            if st == "proc":
                it["sl"].configure(text="⚡", text_color=AC)
                it["pl"].configure(text="0%", text_color=AC)
                it["pbg"].pack(fill="x", padx=12, pady=(0,6), side="bottom")
                it["pfl"].place(x=0,y=0,relheight=1,relwidth=0); it["row"].configure(height=58)
            elif st == "done":
                it["sl"].configure(text="✓", text_color=OK)
                it["pl"].configure(text="Complete", text_color=OK)
                it["pfl"].place(x=0,y=0,relheight=1,relwidth=1); it["pfl"].configure(fg_color=OK)
            elif st == "err":
                it["sl"].configure(text="✗", text_color=ERR)
                it["pl"].configure(text="Failed", text_color=ERR)

        def _hdr(self):
            done = sum(1 for i in self.export_items if i["st"]=="done")
            t = len(self.export_items)
            self.ex_s.configure(text=f"Processing {min(done+1,t)} of {t}")
            self.o_fill.place(x=0,y=0,relheight=1,relwidth=done/t if t else 0)

        def _done(self):
            done = sum(1 for i in self.export_items if i["st"]=="done")
            t = len(self.export_items)
            self.ex_t.configure(text="Export Complete")
            self.ex_s.configure(text=f"{done} of {t} videos created successfully")
            self.o_fill.place(x=0,y=0,relheight=1,relwidth=1); self.o_fill.configure(fg_color=OK)
            self.new_btn.pack(fill="x", side="bottom", pady=(12,0))

        def _reset(self):
            self.mp3s, self.images, self.matches, self.export_items = [], [], {}, []
            self._confirm_row_widgets = []
            self._refresh()
            self._refresh_imgs()
            self._ready()
            self.o_fill.place(x=0,y=0,relheight=1,relwidth=0); self.o_fill.configure(fg_color=AC)
            self._show("select")

    App().mainloop()


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        ensure_deps(); check_ffmpeg(); run_gui()
    elif args[0] == "--setup":
        ensure_deps(); print("Ready. Run without flags to launch.")
    elif args[0] == "--batch":
        check_ffmpeg(); cli_batch(args[1] if len(args)>1 else ".", args[2] if len(args)>2 else None)
    elif args[0] in ("-h","--help"):
        print(__doc__)
    else:
        check_ffmpeg(); cli_single(args[0], args[1] if len(args)>1 else None, args[2] if len(args)>2 else None)
