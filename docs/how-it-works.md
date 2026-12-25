# How GlitchLens works

GlitchLens runs five steps. Only the third needs an AI agent's eyes, and only for the cases that measurement cannot settle.

## 1. Scan

The video is decoded once, with [PyAV](https://github.com/PyAV-Org/PyAV) (FFmpeg). Each frame is reduced to a small grey picture, and these numbers are kept: how much it differs from each of the four frames before, brightness, contrast, structure, and a thumbnail. The sound is reduced to numbers for every 5 milliseconds: loudness, peak, how flat the peaks are, and 24 frequency bands. Memory grows by a small amount per minute, not with resolution.

## 2. Detect

Simple rules look for anything that *could* be a mistake. Most compare each moment with this video's own normal; a few fixed limits remain, such as what counts as black.

| Type | What the rule looks for |
|---|---|
| Black frame | black for up to half a second with a hard edge |
| Wrong or damaged frame | one to three frames that differ from both sides while both sides agree; frames left over at a cut; frames in the wrong order |
| Freeze | the picture stops while the shot was moving, then jumps |
| Flicker | brightness that alternates up and down from frame to frame |
| Sound dropout | sound that falls to nothing and returns within a second, with a hard edge |
| Clipped sound | flat-topped sound at full scale; or a blast of up to a second that reaches full scale, 15 dB above both sides, and stops as hard as it starts |

This step finds too much on purpose. A strobe, a freeze on the beat and a flash to black all pass it.

## 3. Judge

Each candidate is described by its context: distance to the nearest beat and cut, whether the sound changes at the same moment, how often the same thing happens in this video, how strong it is against the video's normal, whether the stray picture is a copy from another moment, and how long it lasts. A small set of decision trees turns this into P(mistake), calibrated on videos the trees had not seen. The answer is `mistake`, `style` or `unsure`, with the two reasons that moved the score most.

The trees are a JSON file inside the package. Nothing is downloaded, and no graphics card is used.

**Look** is for the `unsure` ones. It draws the frames before, during and after, and lines that show where points moved. The picture has a fixed token budget (1,200 by default), and every fact in it is also given as text.

## 4. Fix

| Problem | Repair |
|---|---|
| Black, wrong or damaged frames, short freezes | new frames built between the good neighbours by following the motion from one to the other |
| Flicker | one brightness factor per frame that removes the alternation and keeps slower changes |
| Sound dropout | the best-matching sound from nearby, cross-faded into the gap |
| Clipped sound | peaks rebuilt from the samples around them, then the passage set to the loudness around it |

A repair is refused when it would be guesswork: a long freeze, a long sound gap, a cut inside the damage, or a freeze whose motion cannot be followed with confidence. A bad frame between two different shots is replaced by its neighbour, not by a mixture. The original file is never written to. A sound repair copies the picture stream unchanged, and a picture repair copies the sound unchanged, unless the new file type cannot hold that format; then it is encoded again. Sound is written as AAC with the same channels, or as uncompressed 24-bit sound when the source was lossless and the new file is MOV or MKV. If anything about the format has to change, `fix` says so.

## 5. Verify

The new file is scanned again and compared with the original. Each repair passes only if the problem is gone. The whole file passes only if nothing new appeared and the rest is the same. For that, both files are played side by side: the colour of every small area, fine detail, the time of every frame, mirroring and rotation, the number of tracks, and the level of seven pitch ranges in every channel and sound track. Sync is measured on the sound itself. New encoding always changes a little, so the limits allow for that; a change smaller than them is not noticed. The limits are at the top of `src/glitchlens/compare.py`.

## The prototype it is compared with

GlitchLens began as a prototype with one fixed rule per type and no judgement: everything it found counted as a mistake. It is the baseline in the results table.

## What it does not do

Captions, spelling, lip sync, colour taste, story and picture quality in general are not checked. Mistakes longer than about a second, such as a black gap of several seconds, look like choices to it.
