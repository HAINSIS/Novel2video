"""Assemble the master narration track and assign absolute times to cards.

Each card's mp3 is decoded to a uniform WAV so the concat demuxer can join
them sample-accurately; silence WAVs of the required lengths are generated on
demand and reused.
"""

from __future__ import annotations

from pathlib import Path

from . import tools

SAMPLE_RATE = 48_000
CHANNELS = 2


def _norm_wav(src: str, dst: Path) -> None:
    tools.run([
        tools.ffmpeg(), "-y", "-v", "error",
        "-i", src,
        "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
        "-c:a", "pcm_s16le",
        str(dst),
    ])


def _silence(seconds: float, dst: Path) -> None:
    tools.run([
        tools.ffmpeg(), "-y", "-v", "error",
        "-f", "lavfi",
        "-i", f"anullsrc=r={SAMPLE_RATE}:cl={'stereo' if CHANNELS == 2 else 'mono'}",
        "-t", f"{seconds:.3f}",
        "-c:a", "pcm_s16le",
        str(dst),
    ])


def build(cards, cfg, build_dir: Path, log=print) -> tuple[str, float]:
    """Render `narration.wav`, set card.start/.dur, and return (path, total_seconds).

    A card with `speak=False` occupies `hold` seconds of pure silence; a
    speaking card occupies its real audio length, extended to `hold` if the
    audio came out shorter (title cards, mainly).
    """
    audio_dir = build_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    silence_cache: dict[str, Path] = {}

    def silence_for(seconds: float) -> Path | None:
        if seconds <= 0.001:
            return None
        key = f"{seconds:.3f}"
        if key not in silence_cache:
            path = audio_dir / f"sil_{key.replace('.', '_')}.wav"
            if not path.is_file():
                _silence(seconds, path)
            silence_cache[key] = path
        return silence_cache[key]

    # --- decode each card to a uniform wav and measure it -------------------
    pieces: list[Path] = []                      # concat order, relative to build_dir
    lead_in = float(cfg.pacing["lead_in"])
    if (lead := silence_for(lead_in)) is not None:
        pieces.append(lead)

    clock = lead_in

    for index, card in enumerate(cards):
        if card.speak and card.audio:
            wav = audio_dir / f"card_{index:04d}.wav"
            _norm_wav(card.audio, wav)
            spoken = tools.duration(str(wav))

            card.start = clock
            card.dur = max(spoken, card.hold)
            pieces.append(wav)

            # Pad up to `hold` if the spoken audio was shorter.
            if (pad := silence_for(card.dur - spoken)) is not None:
                pieces.append(pad)
        else:
            card.start = clock
            card.dur = max(card.hold, 0.4)
            if (gap := silence_for(card.dur)) is not None:
                pieces.append(gap)

        clock = card.start + card.dur

        if (gap := silence_for(float(card.pause_after))) is not None:
            pieces.append(gap)
        clock += float(card.pause_after)

    # --- concat -------------------------------------------------------------
    listing = build_dir / "concat.txt"
    listing.write_text(
        "\n".join(f"file '{p.relative_to(build_dir).as_posix()}'" for p in pieces) + "\n",
        encoding="utf-8",
    )

    out = build_dir / "narration.wav"
    tools.run(
        [
            tools.ffmpeg(), "-y", "-v", "error",
            "-f", "concat", "-safe", "0",
            "-i", "concat.txt",
            "-c:a", "pcm_s16le",
            "narration.wav",
        ],
        cwd=str(build_dir),
    )

    total = tools.duration(str(out))
    log(f"  narration: {total / 60:.1f} min ({total:.2f}s) from {len(pieces)} segments")
    return str(out), total
