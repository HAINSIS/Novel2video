"""Turn chapter prose into an ordered list of on-screen Cards.

Recognised markup (plain text or light Markdown):
  ---            front-matter fence; `title:` / `author:` keys inside
  # Heading      chapter title card
  ## Heading     section card
  *** / --- / * * *   scene break (silent visual beat)
  blank line     paragraph boundary
  "quoted..."    paragraph rendered as dialogue
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Words that end in '.' without ending a sentence.
_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "st", "jr", "sr", "vs", "etc", "e.g",
    "i.e", "no", "vol", "fig", "col", "gen", "capt", "lt", "sgt", "rev",
    "hon", "messrs", "mt", "ft", "approx", "inc", "ltd", "co",
}

_SENTENCE_END = re.compile(r"[.!?…]+[\"'”’)\]]*(?:\s+|$)")
_SCENE_BREAK = re.compile(r"^\s*(?:\*\s*){3,}\s*$|^\s*[-—_]{3,}\s*$|^\s*(?:~\s*){3,}\s*$")
_OPEN_QUOTE = ('"', "“", "‘", "'", "—")
_CLAUSE_SPLIT = re.compile(r"(?<=[,;:—])\s+")

# Any letter or digit, in any script. Text without one of these is pronounceable
# by nothing: edge-tts answers a bare "......" line with zero audio bytes, which
# used to abort the whole run part-way through a chapter.
_SPEAKABLE = re.compile(r"[^\W_]", re.UNICODE)


def is_speakable(text: str) -> bool:
    """True if there is anything here for a voice to actually say."""
    return bool(_SPEAKABLE.search(text or ""))


@dataclass
class Card:
    """One on-screen block of text."""

    kind: str                     # title | author | section | narration | dialogue | scene_break | outro
    text: str
    pause_after: float = 0.0
    speak: bool = True
    hold: float = 0.0             # minimum on-screen duration for silent cards

    # Filled in later by the tts / timeline stages.
    audio: str | None = None
    words: list[dict] = field(default_factory=list)
    start: float = 0.0
    dur: float = 0.0

    @property
    def end(self) -> float:
        return self.start + self.dur


@dataclass
class Chapter:
    title: str
    author: str
    cards: list[Card]

    @property
    def word_count(self) -> int:
        return sum(len(c.text.split()) for c in self.cards if c.speak)


def _looks_like_abbrev(text: str, punct_index: int) -> bool:
    """True if the '.' at punct_index terminates a known abbreviation."""
    if text[punct_index] != ".":
        return False
    start = punct_index
    while start > 0 and (text[start - 1].isalpha() or text[start - 1] == "."):
        start -= 1
    token = text[start:punct_index].lower().strip(".")
    if token in _ABBREV:
        return True
    # Single initial, e.g. "J. R. R."
    return len(token) == 1 and token.isalpha()


def split_sentences(paragraph: str) -> list[str]:
    out: list[str] = []
    cursor = 0
    for match in _SENTENCE_END.finditer(paragraph):
        punct_index = match.start()
        if _looks_like_abbrev(paragraph, punct_index):
            continue
        piece = paragraph[cursor:match.end()].strip()
        if piece:
            out.append(piece)
        cursor = match.end()
    remainder = paragraph[cursor:].strip()
    if remainder:
        out.append(remainder)
    return out


def _hard_wrap(sentence: str, limit: int) -> list[str]:
    """Break an over-long sentence on clause boundaries, then on words."""
    if len(sentence) <= limit:
        return [sentence]

    chunks: list[str] = []
    buffer = ""
    for clause in _CLAUSE_SPLIT.split(sentence):
        candidate = f"{buffer} {clause}".strip()
        if buffer and len(candidate) > limit:
            chunks.append(buffer)
            buffer = clause
        else:
            buffer = candidate
    if buffer:
        chunks.append(buffer)

    # Any clause still too long: fall back to word wrapping.
    result: list[str] = []
    for chunk in chunks:
        if len(chunk) <= limit:
            result.append(chunk)
            continue
        buffer = ""
        for word in chunk.split():
            candidate = f"{buffer} {word}".strip()
            if buffer and len(candidate) > limit:
                result.append(buffer)
                buffer = word
            else:
                buffer = candidate
        if buffer:
            result.append(buffer)
    return result


def _group(sentences: list[str], max_chars: int, max_sentences: int) -> list[str]:
    """Pack whole sentences into screen-sized cards."""
    cards: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            cards.append(" ".join(buffer))
            buffer.clear()

    for sentence in sentences:
        for piece in _hard_wrap(sentence, max_chars):
            projected = len(" ".join(buffer + [piece]))
            if buffer and (projected > max_chars or len(buffer) >= max_sentences):
                flush()
            buffer.append(piece)
    flush()
    return cards


def _front_matter(raw: str) -> tuple[dict[str, str], str]:
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, raw
    meta: dict[str, str] = {}
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return meta, "\n".join(lines[index + 1:])
        if ":" in lines[index]:
            key, _, value = lines[index].partition(":")
            meta[key.strip().lower()] = value.strip().strip("\"'")
    return {}, raw


def parse(raw: str, cfg) -> Chapter:
    """Segment raw chapter text into a Chapter of Cards."""
    meta, body = _front_matter(raw)
    pacing = cfg.pacing
    max_chars = cfg.card["max_chars"]
    max_sentences = cfg.card["max_sentences"]

    title = meta.get("title", "")
    author = meta.get("author", "")
    cards: list[Card] = []

    # Split the body into blocks separated by blank lines, preserving order.
    blocks = [b.strip() for b in re.split(r"\n\s*\n", body) if b.strip()]

    for block in blocks:
        lines = [ln for ln in block.splitlines() if ln.strip()]

        # A block may be a lone structural marker.
        if len(lines) == 1:
            line = lines[0].strip()

            if _SCENE_BREAK.match(line):
                cards.append(
                    Card(kind="scene_break", text="◆  ◆  ◆",
                         speak=False, hold=pacing["scene_break_pause"],
                         pause_after=0.0)
                )
                continue

            if line.startswith("# "):
                title = title or line[2:].strip()
                continue

            if line.startswith("## "):
                cards.append(
                    Card(kind="section", text=line[3:].strip(),
                         pause_after=pacing["paragraph_pause"])
                )
                continue

        paragraph = " ".join(ln.strip() for ln in lines)
        is_dialogue = paragraph.lstrip().startswith(_OPEN_QUOTE)
        kind = "dialogue" if is_dialogue else "narration"

        chunks = _group(split_sentences(paragraph), max_chars, max_sentences)
        for index, chunk in enumerate(chunks):
            last = index == len(chunks) - 1
            cards.append(
                Card(
                    kind=kind,
                    text=chunk,
                    pause_after=pacing["paragraph_pause"] if last else pacing["sentence_pause"],
                )
            )

    # Title card goes first, if we found one.
    if title:
        speak = bool(cfg.voice.get("speak_title", True))
        cards.insert(
            0,
            Card(kind="title", text=title, speak=speak,
                 hold=pacing["title_hold"], pause_after=pacing["paragraph_pause"]),
        )
        if author:
            cards.insert(1, Card(kind="author", text=author, speak=False,
                                 hold=1.4, pause_after=pacing["paragraph_pause"]))

    if cards:
        cards[-1].pause_after = pacing["tail"]

    # A punctuation-only paragraph — "......", a row of dots that dodged the
    # scene-break regex — still earns its place on screen as a beat, but must
    # never be sent to the TTS service.
    for card in cards:
        if card.speak and not is_speakable(card.text):
            card.speak = False
            card.hold = max(card.hold, pacing["scene_break_pause"] * 0.5)

    return Chapter(title=title or "Untitled", author=author, cards=cards)
