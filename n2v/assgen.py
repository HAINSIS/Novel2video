"""Emit an ASS subtitle file with word-synchronised (karaoke) text.

ASS karaoke semantics do the heavy lifting: a syllable that has not been sung
yet is drawn in SecondaryColour, and `\\kf` sweeps it into PrimaryColour over
the syllable's duration. Set secondary=dim / primary=bright and you get text
that lights up in time with the narration, for free, in one render pass.
"""

from __future__ import annotations

from pathlib import Path

from .tts import align_words


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def ass_color(rgb: str, alpha: int = 0) -> str:
    """'FFD98A' -> '&H008AD9FF' (ASS stores AABBGGRR)."""
    value = rgb.lstrip("#").strip()
    if len(value) != 6:
        value = "FFFFFF"
    red, green, blue = value[0:2], value[2:4], value[4:6]
    return f"&H{alpha:02X}{blue}{green}{red}".upper()


def timestamp(seconds: float) -> str:
    """Seconds -> ASS 'H:MM:SS.CC'."""
    total_cs = max(0, int(round(seconds * 100)))
    hours, total_cs = divmod(total_cs, 360_000)
    minutes, total_cs = divmod(total_cs, 6_000)
    secs, centis = divmod(total_cs, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def escape(text: str) -> str:
    """Make prose safe inside an ASS Dialogue field."""
    return (
        text.replace("\\", "/")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\n", "\\N")
    )


# --------------------------------------------------------------------------- #
# styles
# --------------------------------------------------------------------------- #

_STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
    "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding"
)


def _styles(cfg) -> list[str]:
    style = cfg.style
    spoken = ass_color(style["spoken_color"])
    unspoken = ass_color(style["unspoken_color"])
    dialogue = ass_color(style["dialogue_color"])
    accent = ass_color(style["accent"])
    outline_col = ass_color("000000")
    back_col = ass_color("000000", alpha=0x78)

    bord = style["outline"]
    shad = style["shadow"]
    mh = style["margin_h"]
    mv = style["margin_v"]
    spacing = style["line_spacing"]

    def row(
        name: str, font: str, size: int, primary: str, secondary: str,
        *, italic: int = 0, align: int = 2, margin_v: int = None, bold: int = 0,
        letter_spacing: int = 0,
    ) -> str:
        return (
            f"Style: {name},{font},{size},{primary},{secondary},{outline_col},{back_col},"
            f"{bold},{italic},0,0,100,100,{letter_spacing},0,1,{bord},{shad},{align},"
            f"{mh},{mh},{mv if margin_v is None else margin_v},1"
        )

    return [
        row("Narration", style["font"], style["font_size"], spoken, unspoken,
            letter_spacing=spacing // 6),
        row("Dialogue", style["font"], style["font_size"], dialogue, unspoken,
            italic=1, letter_spacing=spacing // 6),
        row("Section", style["font"], int(style["font_size"] * 1.2), accent, unspoken,
            align=5),
        row("Title", style["title_font"], style["title_size"], spoken, unspoken,
            align=5, bold=1),
        row("Author", style["title_font"], style["author_size"], accent, accent,
            align=5),
        row("Break", style["font"], int(style["font_size"] * 0.9), accent, accent,
            align=5, letter_spacing=14),
    ]


_STYLE_FOR_KIND = {
    "narration": "Narration",
    "dialogue": "Dialogue",
    "section": "Section",
    "title": "Title",
    "author": "Author",
    "scene_break": "Break",
    "outro": "Title",
}


# --------------------------------------------------------------------------- #
# karaoke line building
# --------------------------------------------------------------------------- #

def _estimate_lines(text: str, font_size: int, usable_width: int) -> int:
    """Greedy word-wrap line count, so we can place things below a wrapped title.

    libass does the real wrapping; we only need a close-enough count. 0.5em is a
    reasonable average advance width for the serif faces used here.
    """
    per_line = max(8, int(usable_width / max(1.0, font_size * 0.5)))
    lines, column = 1, 0
    for word in text.split():
        advance = len(word) + (1 if column else 0)
        if column and column + advance > per_line:
            lines += 1
            column = len(word)
        else:
            column += advance
    return lines


def _karaoke_body(card, window_end: float, lead_tags: str = "") -> str:
    """Build the `{\\kf..}` run for one card, or a plain fade if timings are absent."""
    fallback = "{\\fad(260,260)" + lead_tags + "}" + escape(card.text)

    if not card.words:
        return fallback

    segments = align_words(card.text, card.words)
    if not segments:
        return fallback

    # Only segments carrying real timing anchor the sweep.
    timed = [s for s in segments if s["dur"] > 0 or s["start"] > 0]
    if not timed:
        return fallback

    parts: list[str] = ["{\\fad(260,180)" + lead_tags + "}"]

    # Silence before the first word: burn it with an empty syllable so the
    # sweep stays locked to the audio.
    lead_cs = int(round(timed[0]["start"] * 100))
    if lead_cs > 0:
        parts.append(f"{{\\kf{lead_cs}}}")

    for index, segment in enumerate(timed):
        if index + 1 < len(timed):
            span = timed[index + 1]["start"] - segment["start"]
        else:
            span = max(window_end - card.start - segment["start"], segment["dur"])
        centis = max(1, int(round(span * 100)))
        parts.append(f"{{\\kf{centis}}}{escape(segment['text'])}")

    return "".join(parts)


def _progress_line(cfg, total: float) -> str | None:
    if not cfg.get_path("progress.enabled", True):
        return None

    width = cfg.video["width"]
    height = cfg.video["height"]
    bar = int(cfg.get_path("progress.height", 4))
    colour = ass_color(cfg.get_path("progress.color") or cfg.style["accent"])
    alpha = int(cfg.get_path("progress.alpha", 0x30))
    ms = int(total * 1000)
    y = height - bar

    drawing = f"m 0 0 l {width} 0 l {width} {bar} l 0 {bar}"
    tags = (
        f"\\an7\\pos(0,{y})\\bord0\\shad0\\1c{colour}\\1a&H{alpha:02X}&"
        f"\\fscx0\\t(0,{ms},\\fscx100)\\p1"
    )
    return (
        f"Dialogue: 0,{timestamp(0)},{timestamp(total)},Narration,,0,0,0,,"
        f"{{{tags}}}{drawing}{{\\p0}}"
    )


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def write(cards, cfg, total: float, path: Path) -> int:
    """Write the ASS file; return the number of Dialogue lines emitted."""
    width = cfg.video["width"]
    height = cfg.video["height"]

    head = [
        "[Script Info]",
        "; generated by novel2video",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        _STYLE_FORMAT,
        *_styles(cfg),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events: list[str] = []

    # A title immediately followed by an author share one on-screen window so
    # they appear together rather than in sequence.
    title_window: tuple[float, float] | None = None
    title_text = ""
    has_author = False
    for index, card in enumerate(cards):
        if card.kind == "title":
            title_text = card.text
            end = card.end
            following = cards[index + 1] if index + 1 < len(cards) else None
            if following is not None and following.kind == "author":
                end = following.end
                has_author = True
            title_window = (card.start, end)
            break

    # Lay the title/author pair out as one optically-centred block.
    usable = width - 2 * cfg.style["margin_h"]
    title_lines = _estimate_lines(title_text, cfg.style["title_size"], usable)
    title_line_h = cfg.style["title_size"] * 1.18
    title_block_half = int(title_lines * title_line_h / 2)
    title_shift = int(cfg.style["author_size"] * 0.9) if has_author else 0
    title_centre_y = height // 2 - title_shift
    author_y = title_centre_y + title_block_half + int(cfg.style["author_size"] * 1.5)

    for card in cards:
        style = _STYLE_FOR_KIND.get(card.kind, "Narration")

        if card.kind in ("title", "author") and title_window:
            start, end = title_window
        else:
            start, end = card.start, card.end

        if card.kind == "author":
            body = (
                f"{{\\fad(400,300)\\pos({width // 2},{author_y})}}"
                + escape(card.text)
            )
        elif card.kind == "title":
            body = _karaoke_body(
                card, end, lead_tags=f"\\pos({width // 2},{title_centre_y})"
            )
        elif card.kind == "scene_break":
            body = "{\\fad(420,420)}" + escape(card.text)
        elif not card.speak:
            body = "{\\fad(300,300)}" + escape(card.text)
        else:
            body = _karaoke_body(card, end)

        events.append(
            f"Dialogue: 0,{timestamp(start)},{timestamp(end)},{style},,0,0,0,,{body}"
        )

    if (bar := _progress_line(cfg, total)) is not None:
        events.append(bar)

    path.write_text("\n".join(head + events) + "\n", encoding="utf-8-sig")
    return len(events)
