"""Speech synthesis via edge-tts, with word-level timings and on-disk caching.

edge-tts streams two kinds of chunk: `audio` (mp3 bytes) and `WordBoundary`
(offset + duration in 100-nanosecond ticks). We keep both — the boundaries are
what let the on-screen text light up word by word.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
from pathlib import Path

import edge_tts

from .segment import is_speakable

TICKS_PER_SECOND = 10_000_000

# Bump when the cached payload's meaning changes, to invalidate stale entries.
_CACHE_SCHEMA = 2


class SynthError(RuntimeError):
    pass


class NothingToSay(SynthError):
    """The text held no pronounceable characters. Retrying cannot help."""


def _voice_for(card, cfg) -> dict[str, str]:
    """Resolve which voice settings a card should use."""
    base = {
        "voice": cfg.voice["name"],
        "rate": cfg.voice.get("rate", "+0%"),
        "volume": cfg.voice.get("volume", "+0%"),
        "pitch": cfg.voice.get("pitch", "+0Hz"),
    }
    dialogue = cfg.voice.get("dialogue") or {}
    if card.kind == "dialogue" and dialogue.get("name"):
        base["voice"] = dialogue["name"]
        base["rate"] = dialogue.get("rate", base["rate"])
        base["pitch"] = dialogue.get("pitch", base["pitch"])
    return base


def _cache_key(text: str, params: dict[str, str]) -> str:
    payload = json.dumps(
        {"text": text, "_schema": _CACHE_SCHEMA, **params},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:20]


def _communicate(text: str, params: dict[str, str]):
    """Build a Communicate that emits per-word timings.

    edge-tts >= 7 gained a `boundary` argument that defaults to
    "SentenceBoundary" — with the default you get one event for the whole card
    and the karaoke sweep silently degrades to a plain fade. Older releases have
    no such argument and always emit WordBoundary.
    """
    kwargs = {
        "voice": params["voice"],
        "rate": params["rate"],
        "volume": params["volume"],
        "pitch": params["pitch"],
    }
    try:
        return edge_tts.Communicate(text, boundary="WordBoundary", **kwargs)
    except TypeError:
        return edge_tts.Communicate(text, **kwargs)


async def _synth_one(text: str, params: dict[str, str], mp3_path: Path) -> list[dict]:
    """Synthesise one card, writing mp3 and returning word-boundary events."""
    communicate = _communicate(text, params)

    audio = bytearray()
    words: list[dict] = []

    async for chunk in communicate.stream():
        kind = chunk.get("type")
        if kind == "audio" and chunk.get("data"):
            audio.extend(chunk["data"])
        elif kind == "WordBoundary":
            words.append(
                {
                    "text": chunk["text"],
                    "offset": chunk["offset"],
                    "duration": chunk["duration"],
                }
            )

    if not audio:
        raise NothingToSay(f"no audio returned for: {text[:60]!r}")

    mp3_path.write_bytes(bytes(audio))
    return words


async def _synth_all(cards, cfg, cache_dir: Path, use_cache: bool, log) -> None:
    tts_cfg = cfg.get_path("tts") or {}
    concurrency = max(1, int(tts_cfg.get("concurrency", 3)))
    attempts = max(1, int(tts_cfg.get("retries", 6)))

    semaphore = asyncio.Semaphore(concurrency)
    speaking = [c for c in cards if c.speak and is_speakable(c.text)]
    done = 0

    async def work(card) -> None:
        nonlocal done
        params = _voice_for(card, cfg)
        key = _cache_key(card.text, params)
        mp3_path = cache_dir / f"{key}.mp3"
        json_path = cache_dir / f"{key}.words.json"

        if use_cache and mp3_path.is_file() and json_path.is_file():
            card.words = json.loads(json_path.read_text(encoding="utf-8"))
            card.audio = str(mp3_path)
            done += 1
            log(f"  [{done}/{len(speaking)}] cached   {card.text[:52]}")
            return

        async with semaphore:
            last_error: Exception | None = None
            for attempt in range(attempts):
                try:
                    card.words = await _synth_one(card.text, params, mp3_path)
                    break
                except NothingToSay:
                    raise                                # no amount of retrying helps
                except Exception as exc:                 # network / service hiccup
                    last_error = exc
                    if attempt + 1 == attempts:
                        break
                    # Exponential backoff. A long chapter hits the service a few
                    # hundred times; when it starts refusing, backing off hard is
                    # the only thing that recovers. Jitter keeps the concurrent
                    # workers from retrying in lockstep.
                    delay = min(30.0, 1.5 * (2 ** attempt)) * (0.7 + 0.6 * random.random())
                    log(f"  retry {attempt + 1}/{attempts - 1} in {delay:.0f}s  "
                        f"{card.text[:40]}")
                    await asyncio.sleep(delay)

            # _synth_one only writes the mp3 once the stream completed, so its
            # absence is the reliable signal that every attempt failed.
            if not mp3_path.is_file():
                raise SynthError(
                    f"{card.text[:60]!r}\n      {last_error}"
                ) from last_error

        json_path.write_text(json.dumps(card.words, ensure_ascii=False), encoding="utf-8")
        card.audio = str(mp3_path)
        done += 1
        log(f"  [{done}/{len(speaking)}] synth    {card.text[:52]}")

    # return_exceptions so one dead card cannot discard the work of every other
    # in-flight card — everything that did succeed stays cached for the next run.
    results = await asyncio.gather(
        *(work(card) for card in speaking), return_exceptions=True
    )
    failures = [r for r in results if isinstance(r, BaseException)]
    if failures:
        listing = "\n    - ".join(str(f) for f in failures[:5])
        more = f"\n    ... and {len(failures) - 5} more" if len(failures) > 5 else ""
        raise SynthError(
            f"{len(failures)} of {len(speaking)} cards failed to synthesise:\n"
            f"    - {listing}{more}\n\n"
            f"  {done} cards are cached and will not be re-synthesised.\n"
            f"  Run the same command again to resume from here."
        )


def synthesise(cards, cfg, cache_dir: Path, use_cache: bool = True, log=print) -> None:
    """Populate `card.audio` and `card.words` for every speaking card, in place."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    asyncio.run(_synth_all(cards, cfg, cache_dir, use_cache, log))

    # Word timings are what drive the karaoke sweep; losing them degrades the
    # video to static text, so say so loudly rather than shipping it silently.
    spoken = [c for c in cards if c.speak and is_speakable(c.text)]
    timing_less = [c for c in spoken if not c.words]
    if timing_less:
        log(
            f"  warning: {len(timing_less)}/{len(spoken)} cards have no word timings "
            f"— those will render as static text, not word-by-word."
        )


def align_words(text: str, events: list[dict]) -> list[dict]:
    """Map edge-tts word events back onto the original text.

    The service reports bare word tokens, so punctuation and original casing
    would be lost if we rebuilt the line from them. Instead we walk the source
    string and attach each token's timing to the real substring, then hang any
    trailing punctuation off the preceding word so commas and quotes light up
    with the word they follow.

    Returns a list of {text, start, dur} with times in seconds.
    """
    segments: list[dict] = []
    cursor = 0
    lowered = text.lower()

    for event in events:
        token = event["text"]
        index = text.find(token, cursor)
        if index == -1:
            index = lowered.find(token.lower(), cursor)
        if index == -1:
            continue                                   # token not in source; skip

        gap = text[cursor:index]
        if gap and segments:
            segments[-1]["text"] += gap                # trailing punctuation/space
        elif gap:
            segments.append(
                {"text": gap, "start": event["offset"] / TICKS_PER_SECOND, "dur": 0.0}
            )

        segments.append(
            {
                "text": text[index:index + len(token)],
                "start": event["offset"] / TICKS_PER_SECOND,
                "dur": event["duration"] / TICKS_PER_SECOND,
            }
        )
        cursor = index + len(token)

    tail = text[cursor:]
    if tail:
        if segments:
            segments[-1]["text"] += tail
        else:
            segments.append({"text": tail, "start": 0.0, "dur": 0.0})

    return segments


async def _list_voices() -> list[dict]:
    return await edge_tts.list_voices()


def print_voices(filter_locale: str = "en") -> None:
    voices = asyncio.run(_list_voices())
    rows = [v for v in voices if v["Locale"].lower().startswith(filter_locale.lower())]
    rows.sort(key=lambda v: (v["Locale"], v["ShortName"]))
    print(f"{len(rows)} voices matching locale '{filter_locale}':\n")
    for voice in rows:
        tags = ", ".join(voice.get("VoiceTag", {}).get("VoicePersonalities", []) or [])
        print(f"  {voice['ShortName']:<34} {voice['Gender']:<7} {tags}")
