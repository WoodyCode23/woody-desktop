#!/usr/bin/env python3
"""
Artistic "Stealth" QR Code Generator — Prototype (Steps 1-3).

This prototype implements the first three stages of the pipeline described in
the project specification:

    Step 1  Generate a raw QR code (Level H error correction, smallest version).
    Step 2  Vector Masking Engine — a Dot-Matrix / Halftone camouflage. Instead
            of rigid black/white squares, the whole card becomes a uniform field
            of small circles; the data is hidden in dot *size*.
    Step 3  Computer-Vision Validator — the rendered halftone is fed to OpenCV's
            QRCodeDetector. If it fails to decode, the contrast between the data
            dots and the camouflage field is ramped by 5% and the render/scan is
            retried, looping until a confident pass (or a retry cap).

The trick that makes the output both stealthy *and* scannable:

    A QR decoder samples the *center* of every module to read its bit. So the
    real data is drawn as a dot at each module center (big dot = "black" module,
    nothing = "white" module), while the uniform camouflage dots are placed on
    the OFFSET grid — the module *corners* — where they never sit on a sample
    point. The card reads as an even field of dots to the eye, but the decoder
    still finds clean data at every module center. The three corner Position
    Patterns (and the Version-2 alignment pattern) stay traditional solid
    squares — the "Safe Zones".

Outputs:
    * <name>.svg  — the vector card (Step 2 deliverable; layers are id-tagged
                    for the downstream 3D-extrusion step).
    * <name>.png  — the exact raster that OpenCV validated against.

Step 4 (dual-height 3D extrusion for slicers) is intentionally out of scope for
this prototype; see README.md for how the SVG feeds into it.

Dependencies:  qrcode  pillow  numpy  svgwrite  opencv-python-headless
    pip install qrcode pillow numpy svgwrite opencv-python-headless

Usage:
    python stealth_qr.py "https://example.com/hello" --out card
    python stealth_qr.py "https://example.com" --shorten --filler-scale 0.45
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from typing import List, Optional, Tuple

import numpy as np
import qrcode
from qrcode.constants import ERROR_CORRECT_H
import svgwrite
from PIL import Image, ImageDraw

try:
    import cv2
except ImportError:  # pragma: no cover - dependency guard
    sys.exit(
        "OpenCV is required for the Step 3 validator.\n"
        "Install it with:  pip install opencv-python-headless"
    )


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
@dataclass
class StealthConfig:
    """All tunable knobs for rendering and validation."""

    # Rendering geometry (raster + SVG share these).
    module_px: int = 22          # pixels per QR module in the validation raster
    quiet_modules: int = 4       # white "quiet zone" border, in modules (>=4 recommended)

    # Halftone dot sizing, expressed as a fraction of one module's width.
    #   data_scale   -> diameter of the dot at a "black" module's CENTER (the
    #                   real data; a "white" module gets no center dot).
    #   filler_scale -> diameter of the uniform camouflage dots on the OFFSET
    #                   grid (module corners) that fill the whole card.
    data_scale: float = 0.86
    filler_scale: float = 0.40

    # Step 3 auto-adjust: each failed scan ramps contrast by one 5% step —
    # data dots grow, camouflage dots shrink, widening the readable gap.
    contrast_step: float = 0.05
    max_iterations: int = 12
    data_scale_cap: float = 1.25     # data dots may overlap slightly at the top end
    filler_scale_floor: float = 0.05 # never fully erase the camouflage field

    # Physical card dimensions (mm) — carried into the SVG for the 3D step.
    card_w_mm: float = 85.0
    card_h_mm: float = 55.0

    # Safe zones kept traditional (solid squares) so scanning stays reliable.
    solid_safe_zones: bool = True


# --------------------------------------------------------------------------- #
# Step 1 — Raw QR generation
# --------------------------------------------------------------------------- #
def optimize_payload(url: str, shorten: bool) -> str:
    """
    Payload optimization (spec 2.A). Optionally route the URL through a
    shortening service to keep the matrix small. Degrades gracefully to the
    original URL if the network / service is unavailable, so a print never
    silently points at a dead short-link.
    """
    if not shorten:
        return url
    try:
        import urllib.parse
        import urllib.request

        api = "https://is.gd/create.php?format=simple&url=" + urllib.parse.quote(url, safe="")
        with urllib.request.urlopen(api, timeout=8) as resp:
            short = resp.read().decode("utf-8").strip()
        if short.startswith("http"):
            print(f"[step1] Shortened payload: {url} -> {short}")
            return short
        print("[step1] Shortener returned unexpected response; keeping original URL.")
    except Exception as exc:  # network blocked, timeout, etc.
        print(f"[step1] URL shortening unavailable ({exc}); keeping original URL.")
    return url


def generate_qr(payload: str) -> Tuple[List[List[bool]], int, int]:
    """
    Build the smallest Level-H QR matrix that fits `payload`.

    Returns (matrix, module_count, version). `matrix[r][c]` is True for a
    "black" (data) module. The border is NOT included — we add the quiet zone
    ourselves during rendering.
    """
    qr = qrcode.QRCode(
        version=None,                        # auto-fit to the smallest version...
        error_correction=ERROR_CORRECT_H,    # ...that works at Level H
        box_size=1,
        border=0,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    matrix = [[bool(cell) for cell in row] for row in qr.get_matrix()]
    count = len(matrix)
    print(f"[step1] Generated Version {qr.version} QR ({count}x{count} modules, Level H).")
    if qr.version > 4:
        print(
            f"[step1] WARNING: Version {qr.version} is denser than the spec's "
            f"target (v1-v2). Consider a shorter URL / --shorten for blockier, "
            f"more print-friendly modules."
        )
    return matrix, count, qr.version


# --------------------------------------------------------------------------- #
# Safe-zone detection (finder + alignment patterns)
# --------------------------------------------------------------------------- #
def build_safe_zone_mask(count: int, version: int) -> np.ndarray:
    """
    Mark the modules that must stay traditional (spec 2.B.3).

    Covers the three 7x7 Position Patterns plus their 1-module separator (an
    8x8 block per corner) and, for Version >= 2, the 5x5 alignment pattern near
    the bottom-right. Returns a boolean array `safe[r][c]`.
    """
    safe = np.zeros((count, count), dtype=bool)

    # Three finder patterns (7x7) + separators -> treat as 8x8 corner blocks.
    safe[0:8, 0:8] = True                 # top-left
    safe[0:8, count - 8:count] = True     # top-right
    safe[count - 8:count, 0:8] = True     # bottom-left

    # Alignment pattern(s). v1 has none; v2 has a single centered one. Each is
    # 5x5 (center +/- 2). Skip centers that collide with the finder blocks.
    if version >= 2:
        for cy in _alignment_centers(version):
            for cx in _alignment_centers(version):
                if (cy <= 8 and cx <= 8) or (cy <= 8 and cx >= count - 9) or (
                    cy >= count - 9 and cx <= 8
                ):
                    continue
                safe[cy - 2:cy + 3, cx - 2:cx + 3] = True
    return safe


def _alignment_centers(version: int) -> List[int]:
    """Standard QR alignment-pattern center coordinates for a given version."""
    # Values from the QR spec (Annex E). Only low versions are needed here, but
    # the full table keeps the helper correct if a larger code slips through.
    table = {
        1: [],
        2: [6, 18],
        3: [6, 22],
        4: [6, 26],
        5: [6, 30],
        6: [6, 34],
        7: [6, 22, 38],
    }
    return table.get(version, [])


# --------------------------------------------------------------------------- #
# Step 2 — Vector Masking Engine (Dot-Matrix / Halftone)
# --------------------------------------------------------------------------- #
def _filler_touches_safe(safe: np.ndarray, gx: int, gy: int, count: int) -> bool:
    """A corner-grid point (gx, gy) touches a safe module if any of its 4
    surrounding modules is a safe zone — used to keep finders crisp."""
    for ry in (gy - 1, gy):
        for rx in (gx - 1, gx):
            if 0 <= ry < count and 0 <= rx < count and safe[ry][rx]:
                return True
    return False


def render_raster(
    matrix: List[List[bool]],
    safe: np.ndarray,
    cfg: StealthConfig,
) -> Image.Image:
    """
    Rasterize the halftone card exactly as it will be validated (Step 3).

    Two layers:
      1. Camouflage — a uniform dot at every module *corner* (the offset grid),
         forming the even field that hides the code. These never sit on a
         decoder sample point.
      2. Data — a dot at each "black" module's *center* (the readable bit);
         "white" modules get nothing. Safe-zone modules are solid squares.
    """
    count = len(matrix)
    m = cfg.module_px
    q = cfg.quiet_modules * m
    size = count * m + 2 * q

    img = Image.new("L", (size, size), color=255)  # white background
    draw = ImageDraw.Draw(img)

    # Layer 1: camouflage field on the offset (corner) grid.
    fr = cfg.filler_scale * m / 2.0
    if fr > 0.4:
        for gy in range(count + 1):
            for gx in range(count + 1):
                if cfg.solid_safe_zones and _filler_touches_safe(safe, gx, gy, count):
                    continue
                cx = q + gx * m
                cy = q + gy * m
                draw.ellipse([cx - fr, cy - fr, cx + fr, cy + fr], fill=0)

    # Layer 2: real data at module centers (+ solid safe zones).
    dr = cfg.data_scale * m / 2.0
    for r in range(count):
        for c in range(count):
            if cfg.solid_safe_zones and safe[r][c]:
                if matrix[r][c]:
                    x0 = q + c * m
                    y0 = q + r * m
                    draw.rectangle([x0, y0, x0 + m - 1, y0 + m - 1], fill=0)
                continue
            if matrix[r][c] and dr > 0.4:
                cx = q + c * m + m / 2.0
                cy = q + r * m + m / 2.0
                draw.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=0)
    return img


def render_svg(
    matrix: List[List[bool]],
    safe: np.ndarray,
    cfg: StealthConfig,
    path: str,
) -> None:
    """
    Emit the vector twin of the validated raster.

    Coordinates are in millimetres so the file drops straight into a plotter or
    the downstream 3D-extrusion step. Layers are id-tagged ("card-base",
    "safe-zones", "camouflage", "data") to make later dual-height extrusion
    trivial — all print layers share one Z height for a single filament swap.
    """
    count = len(matrix)
    grid_mm = min(
        cfg.card_w_mm / (count + 2 * cfg.quiet_modules),
        cfg.card_h_mm / (count + 2 * cfg.quiet_modules),
    )
    span = (count + 2 * cfg.quiet_modules) * grid_mm
    ox = (cfg.card_w_mm - span) / 2.0 + cfg.quiet_modules * grid_mm
    oy = (cfg.card_h_mm - span) / 2.0 + cfg.quiet_modules * grid_mm

    dwg = svgwrite.Drawing(
        path,
        size=(f"{cfg.card_w_mm}mm", f"{cfg.card_h_mm}mm"),
        viewBox=f"0 0 {cfg.card_w_mm} {cfg.card_h_mm}",
    )
    # Substrate outline (base card) — reference for the 3D base layer.
    dwg.add(
        dwg.rect(
            insert=(0, 0),
            size=(cfg.card_w_mm, cfg.card_h_mm),
            fill="white",
            stroke="#cccccc",
            stroke_width=0.2,
            id="card-base",
        )
    )
    safe_layer = dwg.g(id="safe-zones", fill="black")
    filler_layer = dwg.g(id="camouflage", fill="black")
    data_layer = dwg.g(id="data", fill="black")

    # Camouflage field (offset grid).
    fr = cfg.filler_scale * grid_mm / 2.0
    if fr > 0.02:
        for gy in range(count + 1):
            for gx in range(count + 1):
                if cfg.solid_safe_zones and _filler_touches_safe(safe, gx, gy, count):
                    continue
                filler_layer.add(dwg.circle(center=(ox + gx * grid_mm, oy + gy * grid_mm), r=fr))

    # Data + safe zones.
    dr = cfg.data_scale * grid_mm / 2.0
    for r in range(count):
        for c in range(count):
            x = ox + c * grid_mm
            y = oy + r * grid_mm
            if cfg.solid_safe_zones and safe[r][c]:
                if matrix[r][c]:
                    safe_layer.add(dwg.rect(insert=(x, y), size=(grid_mm, grid_mm)))
                continue
            if matrix[r][c] and dr > 0.02:
                data_layer.add(
                    dwg.circle(center=(x + grid_mm / 2.0, y + grid_mm / 2.0), r=dr)
                )

    dwg.add(filler_layer)
    dwg.add(safe_layer)
    dwg.add(data_layer)
    dwg.save()


# --------------------------------------------------------------------------- #
# Step 3 — Computer-Vision Validator
# --------------------------------------------------------------------------- #
def validate_scan(img: Image.Image, expected: str) -> bool:
    """
    Return True iff OpenCV decodes `expected` from the rendered card.

    Uses cv2.QRCodeDetector on the grayscale raster. A decode of any *other*
    string is treated as a failure (should not happen in practice).
    """
    arr = np.array(img)  # grayscale uint8
    detector = cv2.QRCodeDetector()
    data, points, _ = detector.detectAndDecode(arr)
    if not data:
        return False
    if data != expected:
        print(f"[step3] Decoded unexpected payload: {data!r}")
        return False
    return True


def bump_contrast(cfg: StealthConfig) -> StealthConfig:
    """Auto-Adjust: grow data dots and shrink camouflage dots by one 5% step."""
    new_data = min(cfg.data_scale * (1 + cfg.contrast_step), cfg.data_scale_cap)
    new_filler = max(cfg.filler_scale * (1 - cfg.contrast_step), cfg.filler_scale_floor)
    return replace(cfg, data_scale=new_data, filler_scale=new_filler)


def run_validation_loop(
    matrix: List[List[bool]],
    safe: np.ndarray,
    cfg: StealthConfig,
    expected: str,
) -> Tuple[Image.Image, StealthConfig, bool]:
    """
    Step 3 loop: render -> scan -> (fail? bump contrast, retry).

    Returns the last rendered image, the config that produced it, and whether a
    confident scan was achieved.
    """
    for i in range(1, cfg.max_iterations + 1):
        img = render_raster(matrix, safe, cfg)
        if validate_scan(img, expected):
            print(
                f"[step3] PASS on attempt {i} "
                f"(data_scale={cfg.data_scale:.3f}, filler_scale={cfg.filler_scale:.3f})."
            )
            return img, cfg, True

        bumped = bump_contrast(cfg)
        print(
            f"[step3] attempt {i} did not decode — raising contrast: "
            f"data {cfg.data_scale:.3f}->{bumped.data_scale:.3f}, "
            f"filler {cfg.filler_scale:.3f}->{bumped.filler_scale:.3f}."
        )
        if (
            bumped.data_scale == cfg.data_scale
            and bumped.filler_scale == cfg.filler_scale
        ):
            print("[step3] Contrast is maxed out; cannot ramp further.")
            cfg = bumped
            break
        cfg = bumped

    img = render_raster(matrix, safe, cfg)
    ok = validate_scan(img, expected)
    if ok:
        print("[step3] PASS at max contrast.")
    else:
        print(
            "[step3] FAIL: could not achieve a confident scan within "
            f"{cfg.max_iterations} attempts. Try a shorter URL (--shorten), a "
            "larger --module-px, or a smaller starting --filler-scale."
        )
    return img, cfg, ok


# --------------------------------------------------------------------------- #
# CLI / pipeline
# --------------------------------------------------------------------------- #
def build_config(args: argparse.Namespace) -> StealthConfig:
    cfg = StealthConfig()
    if args.module_px is not None:
        cfg = replace(cfg, module_px=args.module_px)
    if args.data_scale is not None:
        cfg = replace(cfg, data_scale=args.data_scale)
    if args.filler_scale is not None:
        cfg = replace(cfg, filler_scale=args.filler_scale)
    if args.quiet_modules is not None:
        cfg = replace(cfg, quiet_modules=args.quiet_modules)
    return cfg


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Artistic 'Stealth' QR generator — prototype (Steps 1-3).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("url", help="Target URL to encode.")
    parser.add_argument("--out", default="stealth_card", help="Output basename (no extension).")
    parser.add_argument(
        "--style",
        choices=["halftone"],
        default="halftone",
        help="Camouflage style (only 'halftone' is implemented in this prototype).",
    )
    parser.add_argument("--shorten", action="store_true", help="Route the URL through is.gd first.")
    parser.add_argument("--module-px", type=int, default=None, help="Pixels per module in the raster.")
    parser.add_argument("--data-scale", type=float, default=None, help="Starting data-dot diameter / module.")
    parser.add_argument("--filler-scale", type=float, default=None, help="Starting camouflage-dot diameter / module.")
    parser.add_argument("--quiet-modules", type=int, default=None, help="Quiet-zone width in modules.")
    parser.add_argument("--no-svg", action="store_true", help="Skip SVG export (raster only).")
    args = parser.parse_args(argv)

    cfg = build_config(args)

    # Step 1 --------------------------------------------------------------- #
    payload = optimize_payload(args.url, args.shorten)
    matrix, count, version = generate_qr(payload)
    safe = build_safe_zone_mask(count, version)

    # Steps 2 + 3 (render / validate / auto-adjust loop) ------------------- #
    img, final_cfg, ok = run_validation_loop(matrix, safe, cfg, payload)

    # Persist outputs ------------------------------------------------------ #
    png_path = f"{args.out}.png"
    img.save(png_path)
    print(f"[out] Wrote validated raster: {png_path}")

    if not args.no_svg:
        svg_path = f"{args.out}.svg"
        render_svg(matrix, safe, final_cfg, svg_path)
        print(f"[out] Wrote vector card:     {svg_path}")

    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
