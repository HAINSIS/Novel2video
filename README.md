# novel2video

Turns a prose chapter into a narrated 1080p video: text-to-speech narration with
on-screen text that lights up word by word, over a procedurally animated
background. No image assets, no GPU, no API keys, no paid services.

---

## 1. One-time setup

Already done on this machine, but for reference:

```bash
winget install --id Gyan.FFmpeg -e     # ffmpeg + ffprobe
pip install edge-tts                   # Microsoft neural TTS
```

**Restart your shell after installing ffmpeg** so it lands on `PATH`. You don't
strictly have to — `n2v/tools.py` also searches the WinGet install directories —
but it makes life easier.

Requirements: Python 3.9+, and an internet connection while synthesising
(edge-tts is a cloud service; everything else is local).

---

## 2. The 30-second version

```bash
# 1. Drop your chapter in chapters/
# 2. Check how it will be broken up  (costs nothing, synthesises nothing)
python build.py chapters/my-chapter.md --dry-run

# 3. Render the first 8 cards as a fast preview
python build.py chapters/my-chapter.md --limit 8 --preset veryfast

# 4. Happy? Render the whole thing
python build.py chapters/my-chapter.md
```

Outputs land in `out/`:

| File | What it is |
|---|---|
| `out/my-chapter.mp4` | The video. Narration is **muxed in** as AAC-LC. |
| `out/my-chapter.mp3` | The same narration, audio only. A byproduct — skip it with `--no-audio-export`. |

---

## 3. Writing the chapter file

Plain `.txt` works. Light Markdown gives you more control. Everything is
optional — the only thing that matters is blank lines between paragraphs.

```markdown
---
title: Chapter Fourteen — The Ashen Gate
author: Your Name
---

The first paragraph. Blank lines separate paragraphs, and each paragraph is
split into sentence-sized cards automatically.

"Dialogue gets its own styling," she said. "Italic, and a warmer colour."

***

That divider is a scene break — a silent held beat with a diamond glyph.

## A section heading

Renders as a centred accent-coloured card.
```

### What the segmenter recognises

| Markup | Becomes |
|---|---|
| `---` fence at the very top | Front matter; reads `title:` and `author:` |
| `# Heading` | Chapter title card (large, centred, narrated) |
| `## Heading` | Section card (centred, accent colour) |
| `***` / `* * *` / `---` / `~~~` (3+ chars, alone on a line) | Scene break — silent visual beat |
| Blank line | Paragraph boundary → longer pause |
| Paragraph starting with `"`, `"`, `'` or `—` | Styled as dialogue |

Sentences are packed into cards of at most **190 characters / 2 sentences**
(`[card]` in `config.toml`). Sentence splitting knows about `Mr.`, `Dr.`, `etc.`
and initials like `J. R. R.`, so those won't cause a false break. A single
sentence longer than the limit is broken on clause boundaries (`,` `;` `:` `—`)
rather than mid-phrase.

**Title without a Markdown heading?** Use front matter. **No title at all?**
Omit both and no title card is generated.

---

## 4. Choosing a voice

```bash
python build.py --voices          # all English voices
python build.py --voices en-GB    # narrow it down
python build.py --voices fil      # Filipino
```

Then either set it in `config.toml` under `[voice] name`, or override per-run:

```bash
python build.py chapters/my-chapter.md --voice en-GB-RyanNeural --rate "-8%"
```

Good narration voices to try: `en-US-AriaNeural` (default), `en-GB-RyanNeural`,
`en-GB-SoniaNeural`, `en-US-GuyNeural`, `en-AU-NatashaNeural`.

**A second voice for dialogue** — set `[voice.dialogue] name` and quoted
paragraphs get narrated by that voice instead:

```toml
[voice.dialogue]
name  = "en-GB-SoniaNeural"
pitch = "+5Hz"
```

---

## 5. Config worth knowing

All in `config.toml`. Every key has a built-in default, so deleting one is safe.

| Section | Use it to |
|---|---|
| `[voice]` | voice, rate, pitch, whether the title is read aloud |
| `[pacing]` | pause lengths — the main lever on how the video *feels* |
| `[card]` | how much text is on screen at once |
| `[video]` | resolution, fps, `crf` quality, encoder `preset` |
| `[style]` | fonts, sizes, spoken/unspoken colours, margins |
| `[background]` | gradient colours, drift speed, film grain, vignette |
| `[audio]` | loudness normalisation (**leave on** — raw TTS is ~10 dB too quiet) |
| `[waveform]` | bottom audio visualiser — see Known issues |
| `[progress]` | thin progress bar along the bottom edge |
| `[music]` | optional looping ambient bed, with sidechain ducking |

### The two knobs that change the look most

**Pacing** — if it feels rushed, raise these:

```toml
[pacing]
sentence_pause  = 0.28   # between cards in a paragraph
paragraph_pause = 0.70   # between paragraphs
```

**Palette** — any 2–8 hex colours, used as an animated gradient:

```toml
[background]
colors = ["0F0C29", "302B63", "24243E"]   # default: deep indigo night
# colors = ["1A1A2E", "16213E", "0F3460"] # colder blue
# colors = ["2D1B0E", "4A2C17", "1A0F08"] # warm sepia / lamplight
```

### Ambient music

```toml
[music]
enabled = true
path    = "assets/music/ambient.mp3"
gain_db = -26     # static attenuation
duck    = true    # sidechain-compress under the narration
```

The file loops automatically to fill the runtime, however short it is.

---

## 6. All CLI flags

```
python build.py CHAPTER [options]

  -c, --config PATH     config file (default: config.toml)
  -o, --out DIR         output directory (default: out/)
      --voice NAME      override [voice].name
      --rate PCT        override [voice].rate, e.g. "-10%"
      --preset NAME     x264 preset: ultrafast|veryfast|fast|medium|slow
      --crf N           quality, lower = better/bigger (18-24 sane)
      --limit N         only render the first N cards (preview)
      --dry-run         show the card breakdown, synthesise nothing
      --no-cache        re-synthesise all audio
      --no-audio-export skip the standalone .mp3
      --voices [LOCALE] list voices and exit
```

---

## 7. Caching — why iterating is cheap

Synthesised audio is cached in `build/_cache/`, keyed by **text + voice
settings**. This matters a lot:

- Changing **colours, fonts, pacing, resolution** → no re-synthesis. Only the
  encode runs.
- Changing **the voice, rate, or pitch, or editing the prose** → only the
  affected cards are re-synthesised.

So the expensive first run happens once. Restyling afterwards is just the encode.

Delete `build/` to reset everything.

---

## 8. What to expect timewise

Rough numbers from this machine (GTX 1070, but the render is CPU-bound —
the GPU is not used):

- Speech runs ~150 words/minute including pauses, so **3,000 words ≈ 20 minutes** of video.
- Encoding runs at **roughly real time** at `--preset veryfast`. A 20-minute
  chapter takes about 20 minutes to encode, plus a couple of minutes of TTS.
- File size lands around **8–12 MB per minute** at `crf 20`.

The bottleneck is the `gradients` and `noise` video filters, not x264. Setting
`background.grain = 0` is the single biggest speedup if you're impatient.

---

## 9. Batch a whole book

```bash
for f in chapters/*.md; do
  python build.py "$f" --preset medium
done
```

Each chapter gets its own `build/<stem>/` directory, and the TTS cache is shared
across all of them.

---

## 10. Known issues

- **The waveform visualiser is effectively invisible.** At 30 fps there are only
  ~1600 audio samples per frame spread across 1920 px, so `showwaves` draws a
  near-flat 1-pixel line. Cosmetic only. Set `waveform.enabled = false` in
  `config.toml` to remove it cleanly. A bar-spectrum replacement
  (`showfreqs`) is the likely fix and is not yet implemented.
- **edge-tts needs internet** and is rate-limited. Synthesis runs 4 cards
  concurrently with 3 retries; a very long chapter may occasionally need a re-run
  (the cache means it resumes rather than restarting).
- **Fonts** are resolved by name through fontconfig. `Georgia` ships with
  Windows. If you set a font you don't have, libass silently substitutes another —
  check a preview frame if the text looks wrong.
- **Long titles** wrap; the author line is positioned from an *estimated* line
  count, so a very long title may need `style.title_size` reduced.

---

## 11. Project layout

```
novel2video/
  build.py              CLI orchestrator
  config.toml           all tunables
  chapters/             your source text
  out/                  finished .mp4 + .mp3
  build/
    _cache/             synthesised audio, keyed by text+voice (shared)
    <stem>/             per-chapter intermediates
      narration.wav     the assembled master track
      subs.ass          generated kinetic subtitles
      ffmpeg_cmd.txt    the exact render command, for debugging
  n2v/
    tools.py            locates ffmpeg/ffprobe, runs commands
    config.py           TOML loading over defaults
    segment.py          prose -> Cards
    tts.py              edge-tts + word-level timings + cache
    timeline.py         assembles narration.wav, assigns absolute times
    assgen.py           emits the karaoke ASS file
    render.py           builds and runs the ffmpeg graph
```

### How the word-by-word effect actually works

There's no frame-by-frame animation. edge-tts reports a `WordBoundary` event per
word (offset + duration in 100-nanosecond ticks). Those get aligned back onto the
original text — so punctuation and casing survive — and emitted as ASS karaoke
`\kf` tags. libass then sweeps each word from `SecondaryColour` (dim) to
`PrimaryColour` (bright) at exactly the right moment, in a single render pass.

One trap worth recording: **edge-tts 7.x defaults to
`boundary="SentenceBoundary"`**, which returns one event for the whole card. With
that default the karaoke silently degrades to static text. `tts.py` requests
`"WordBoundary"` explicitly and warns if any card comes back without timings.
