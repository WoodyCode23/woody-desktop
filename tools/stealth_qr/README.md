# Artistic "Stealth" QR Code Business Card Generator

A prototype pipeline that hides a scannable QR code inside a uniform field of
dots, so the finished 3D-printed business card reads as an abstract halftone
pattern rather than an obvious black-and-white square — while a phone camera
still decodes it instantly.

This directory contains the **prototype for Steps 1–3** of the full project
spec:

| Step | What it does | Status |
|------|--------------|--------|
| **1. Raw QR** | Generate a Level-H QR (max error correction) at the smallest version that fits the URL. | ✅ implemented |
| **2. Vector Masking Engine** | Dot-Matrix / Halftone camouflage — the whole card becomes an even grid of circles; data is hidden in dot *size*. | ✅ implemented (halftone) |
| **3. CV Validator** | Feed the render to OpenCV `QRCodeDetector`; on failure, ramp contrast +5% and retry until it decodes. | ✅ implemented |
| **4. 3D Extrusion** | Dual-height SVG/STL for a single-filament color swap. | ⏳ future work (SVG is emitted layer-tagged and ready) |

## Why it actually scans

A QR decoder reads each module by **sampling the pixel at the module's center**.
Naïvely filling the whole card with dots puts a dot at every center, which flips
every "white" module to "black" and destroys the data far beyond what Level H
can repair.

The trick this prototype uses:

- **Real data** is drawn at each module's **center** — a large dot for a
  "black" module, nothing for a "white" module. Every sample point stays
  truthful.
- **Camouflage dots** are placed on the **offset grid** (the module *corners*),
  where they fill the card evenly but never land on a sample point.
- **Safe Zones** — the three corner Position Patterns and the Version-2
  alignment pattern — stay as traditional solid squares so detection locks on
  reliably.

The result is an even dot field to the eye, clean data to the decoder.

## Install

Requires Python 3.9+.

```bash
cd tools/stealth_qr
python -m pip install -r requirements.txt
```

That pulls in:

- **qrcode** — QR matrix generation (Step 1)
- **Pillow** — raster rendering for validation
- **numpy** — matrix / mask handling
- **svgwrite** — vector (SVG) output (Step 2)
- **opencv-python-headless** — the `QRCodeDetector` validator (Step 3)

> Use `opencv-python` instead of `opencv-python-headless` if you want to
> `cv2.imshow()` the intermediate renders on a desktop with a GUI.

## Usage

```bash
# Simplest run — encodes the URL, auto-validates, writes card.png + card.svg
python stealth_qr.py "https://example.com/hello" --out card

# Shorten the URL first (via is.gd) to keep the matrix small and blocky
python stealth_qr.py "https://example.com/a/very/long/path" --shorten --out card

# Push the stealth harder; the Step-3 loop will ramp contrast back if needed
python stealth_qr.py "https://example.com" --filler-scale 0.55 --data-scale 0.7
```

### Outputs

- `card.png` — the exact raster OpenCV validated (proof it scans).
- `card.svg` — the vector card in millimetres, with id-tagged layers
  (`card-base`, `camouflage`, `safe-zones`, `data`) ready for the 3D step.

### Options

| Flag | Meaning | Default |
|------|---------|---------|
| `--out` | Output basename (no extension) | `stealth_card` |
| `--style` | Camouflage style (`halftone` only, for now) | `halftone` |
| `--shorten` | Route the URL through is.gd first (graceful fallback if offline) | off |
| `--module-px` | Pixels per module in the validation raster | 22 |
| `--data-scale` | Starting data-dot diameter ÷ module width | 0.86 |
| `--filler-scale` | Starting camouflage-dot diameter ÷ module width | 0.40 |
| `--quiet-modules` | Quiet-zone width, in modules (≥4 recommended) | 4 |
| `--no-svg` | Skip SVG export (raster only) | off |

**Stealth vs. reliability:** a larger `--filler-scale` and smaller
`--data-scale` make the code blend in more, but risk a failed scan. The Step-3
loop automatically widens the gap (bigger data dots, smaller camouflage dots) in
5% steps until OpenCV decodes it, so you can start aggressive and let the
validator pull it back to a safe point.

Exit code is `0` on a confident scan, `2` if the loop could not reach one.

## Roadmap (Step 4 — 3D extrusion)

The SVG is already split into layers at a single Z plane, which is exactly what
a single-filament color-swap print needs:

- **Base layer:** card substrate, 85 mm × 55 mm × 1.2 mm.
- **Top layer:** every dot / square (`camouflage` + `safe-zones` + `data`)
  extruded to the same height, 1.2 mm → 2.0 mm.

A follow-up can extrude those layers to STL/3MF (e.g. with `trimesh` or
`numpy-stl`, or by importing the SVG into Blender / a slicer's SVG-to-mesh
importer). The Line-Art / Topographic camouflage style (spec 2.B.2) is the other
natural next addition.
