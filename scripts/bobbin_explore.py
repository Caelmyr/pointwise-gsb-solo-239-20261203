"""Evidence exploration for the ST749 bobbin-restart teaching set.

Read-only analysis. Run with isolated Python; the trusted site-packages path is
inserted explicitly. Paths are passed as arguments, nothing is imported from the
data directory.
"""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(sys.argv[1])


def load_rgb(name):
    return np.asarray(Image.open(ROOT / name).convert('RGB'))


def load_mask(name):
    return np.asarray(Image.open(ROOT / name).convert('L')) >= 128


def near(rgb, target, tol):
    t = np.asarray(target, dtype=np.int16)
    return np.all(np.abs(rgb.astype(np.int16) - t) <= tol, axis=2)


def distinct_colours(rgb):
    flat = rgb.reshape(-1, 3)
    cols, counts = np.unique(flat, axis=0, return_counts=True)
    order = np.argsort(-counts)
    return [(tuple(cols[i]), int(counts[i])) for i in order]


def box_pixels(rgb, box):
    x0, y0, x1, y1 = box
    return rgb[y0:y1 + 1, x0:x1 + 1]


CASES = ['pause-18', 'pause-37', 'return-21', 'return-34', 'return-58',
         'return-62', 'return-76', 'return-91']

BLUE_STD = (48, 60, 125)
BLUE_TOL = 8
TAG_ORIG = (180, 90, 42)
TAG_REWORK = (121, 178, 54)
TIE = (156, 54, 95)
FEET = {'left': ([14, 10, 20, 16], (40, 130, 156)),
        'right': ([140, 12, 145, 17], (96, 56, 126))}

for serial in CASES:
    rgb = load_rgb(f'{serial}-back.png')
    mask = load_mask(f'{serial}-mask.png')
    print('=' * 78)
    print(serial, 'shape', rgb.shape, 'masked-out px', int((~mask).sum()))
    print(' distinct colours:', distinct_colours(rgb))
    for side, (box, expect) in FEET.items():
        patch = box_pixels(rgb, box)
        ok = near(patch, expect, 0)
        print(f'  foot {side} box={box} expect={expect}: all-match={bool(ok.all())} '
              f'match-frac={float(ok.mean()):.3f} mask-frac={float(box_pixels(mask, box).mean()):.3f}')
    blue = near(rgb, BLUE_STD, BLUE_TOL) & mask
    ys, xs = np.nonzero(blue)
    if len(xs):
        print(f'  blue px={len(xs)} x-range=({xs.min()},{xs.max()}) y-range=({ys.min()},{ys.max()})')
        # per-column blue occupancy within back-channel working band rows 49..61
        band = np.zeros(rgb.shape[:2], bool)
        band[49:62, 39:131] = True
        in_band = blue & band
        cols = np.nonzero(in_band.any(axis=0))[0]
        rows = np.nonzero(in_band.any(axis=1))[0]
        print(f'  blue in channel band cols=({cols.min() if len(cols) else None},{cols.max() if len(cols) else None}) '
              f'rows=({rows.min() if len(rows) else None},{rows.max() if len(rows) else None}) px={int(in_band.sum())}')
        # continuity: every column 40..130 has >=1 blue px in band?
        per_col = in_band.sum(axis=0)
        missing = [c for c in range(40, 131) if per_col[c] == 0]
        print(f'  continuous cols 40..130 missing={missing}')
    else:
        print('  blue: NONE within mask')
    for label, colour in (('orig-tag', TAG_ORIG), ('rework-tag', TAG_REWORK), ('tie', TIE)):
        m = near(rgb, colour, 0) & mask
        ys2, xs2 = np.nonzero(m)
        if len(xs2):
            print(f'  {label} {colour}: n={len(xs2)} x=({xs2.min()},{xs2.max()}) y=({ys2.min()},{ys2.max()})')
        else:
            print(f'  {label} {colour}: none')
    # guard band cols 73..116 rows 72..86: any blue throw-off?
    guard = np.zeros(rgb.shape[:2], bool)
    guard[72:87, 73:117] = True
    gb = blue & guard
    print(f'  guard-band blue px={int(gb.sum())} (throw-off check)')
