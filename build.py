#!/usr/bin/env python
"""novel2video — render a prose chapter into a narrated 1080p video.

    python build.py chapters/sample-chapter.md
    python build.py chapters/ch01.md --voice en-GB-RyanNeural --preset veryfast
    python build.py chapters/ch01.md --dry-run          # show the card breakdown
    python build.py chapters/ch01.md --limit 8          # quick 30s preview
    python build.py --voices en                         # list available voices
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# The Windows console defaults to cp1252, which cannot encode the box-drawing
# and typographic characters used in both the status output and the prose.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

from n2v import assgen, config, render, segment, timeline, tools, tts  # noqa: E402


def human(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="build.py",
        description="Render a prose chapter into a narrated 1080p video.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("chapter", nargs="?", help="path to the chapter .md/.txt")
    parser.add_argument("-c", "--config", default=str(ROOT / "config.toml"))
    parser.add_argument("-o", "--out", default=str(ROOT / "out"))
    parser.add_argument("--voice", help="override [voice].name")
    parser.add_argument("--rate", help="override [voice].rate, e.g. -10%%")
    parser.add_argument("--preset", help="override [video].preset")
    parser.add_argument("--crf", type=int, help="override [video].crf")
    parser.add_argument("--limit", type=int, help="only render the first N cards")
    parser.add_argument("--no-cache", action="store_true", help="re-synthesise all audio")
    parser.add_argument("--no-audio-export", action="store_true",
                        help="skip the standalone .mp3 written next to the video")
    parser.add_argument("--dry-run", action="store_true",
                        help="segment and report, synthesise nothing")
    parser.add_argument("--voices", nargs="?", const="en", metavar="LOCALE",
                        help="list edge-tts voices and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.voices:
        tts.print_voices(args.voices)
        return 0

    if not args.chapter:
        print("error: no chapter given. See --help.", file=sys.stderr)
        return 2

    chapter_path = Path(args.chapter)
    if not chapter_path.is_file():
        print(f"error: chapter not found: {chapter_path}", file=sys.stderr)
        return 2

    cfg = config.load(args.config)
    if args.voice:
        cfg["voice"]["name"] = args.voice
    if args.rate:
        cfg["voice"]["rate"] = args.rate
    if args.preset:
        cfg["video"]["preset"] = args.preset
    if args.crf is not None:
        cfg["video"]["crf"] = args.crf

    started = time.time()

    # ---- 1. segment --------------------------------------------------------
    raw = chapter_path.read_text(encoding="utf-8")
    chapter = segment.parse(raw, cfg)
    cards = chapter.cards
    if args.limit:
        cards = cards[: args.limit]
        chapter.cards = cards

    speaking = sum(1 for c in cards if c.speak)
    print(f"\n▸ {chapter.title}" + (f" — {chapter.author}" if chapter.author else ""))
    print(f"  {len(cards)} cards ({speaking} spoken), {chapter.word_count} words")

    if args.dry_run:
        print()
        for index, card in enumerate(cards):
            marker = " " if card.speak else "·"
            print(f"  {index:>3} {marker} [{card.kind:<11}] {card.text[:78]}")
        print(f"\n  dry run — nothing synthesised.")
        return 0

    try:
        tools.ffmpeg(), tools.ffprobe()
    except tools.ToolMissing as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 3

    build_dir = ROOT / "build" / chapter_path.stem
    build_dir.mkdir(parents=True, exist_ok=True)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{chapter_path.stem}.mp4"

    # ---- 2. synthesise -----------------------------------------------------
    print("\n▸ synthesising narration")
    try:
        tts.synthesise(
            cards, cfg,
            cache_dir=ROOT / "build" / "_cache",
            use_cache=not args.no_cache,
        )
    except tts.SynthError as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 4

    # ---- 3. timeline -------------------------------------------------------
    print("\n▸ assembling audio")
    narration, total = timeline.build(cards, cfg, build_dir)

    # ---- 4. subtitles ------------------------------------------------------
    print("\n▸ generating kinetic text")
    lines = assgen.write(cards, cfg, total, build_dir / "subs.ass")
    print(f"  {lines} ASS events")

    # ---- 5. render ---------------------------------------------------------
    print("\n▸ rendering")
    render.render(build_dir, str(out_path), cfg, total)
    if not args.no_audio_export:
        render.export_audio(build_dir, str(out_dir / f"{chapter_path.stem}.mp3"), cfg)

    elapsed = time.time() - started
    ratio = total / elapsed if elapsed else 0
    print(f"\n✓ done in {human(elapsed)} — {human(total)} of video ({ratio:.1f}x realtime)")
    print(f"  {out_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
