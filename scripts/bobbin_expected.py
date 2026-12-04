"""Exact evidence metrics expected from the ST749 work card, computed from pixels."""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

from pathlib import Path
import math
import numpy as np
from PIL import Image

ROOT = Path(sys.argv[1])
SCALE = 0.1


def rgb(name):
    return np.asarray(Image.open(ROOT / name).convert('RGB'))


def mask(name):
    return np.asarray(Image.open(ROOT / name).convert('L')) >= 128


def colour_map(img, target, tol=0):
    return np.all(np.abs(img.astype(np.int16) - np.asarray(target, np.int16)) <= tol, axis=2)


BLUE = (48, 60, 125)
TAG = (180, 90, 42)
REWORK = (121, 178, 54)
TIE = (156, 54, 95)
# channel band rows 49..61, cols 39..130 ; guard band rows 72..86 cols 73..116
BAND_ROWS = (49, 61)
BAND_COLS = (39, 130)
GUARD_ROWS = (72, 86)
GUARD_COLS = (73, 116)


def band(shape, rows, cols):
    out = np.zeros(shape, bool)
    out[rows[0]:rows[1] + 1, cols[0]:cols[1] + 1] = True
    return out


def polyline_length(points_px, scale):
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points_px, points_px[1:]):
        total += math.hypot(x1 - x0, y1 - y0) * scale
    return total


for serial in ('pause-18', 'pause-37'):
    img = rgb(f'{serial}-back.png')
    sup = mask(f'{serial}-mask.png')
    h, w = sup.shape
    blue = colour_map(img, BLUE, 8) & sup
    chan = band(sup.shape, BAND_ROWS, BAND_COLS)
    guard = band(sup.shape, GUARD_ROWS, GUARD_COLS)

    per_col = (blue & chan).sum(axis=0)
    missing = [c for c in range(40, 131) if per_col[c] == 0]
    # channel occupied extent
    occ_cols = np.nonzero((blue & chan).any(axis=0))[0]
    # guard throw-off
    guard_blue = int((blue & guard).sum())
    # free tail: blue outside the channel band
    free = blue & ~chan
    fy, fx = np.nonzero(free)
    # free polyline: ordered from the channel exit. Reconstruct via column-wise rows.
    free_cols = sorted(set(int(x) for x in fx)) if len(fx) else []

    # tag / tie evidence
    def centres(colour):
        m = colour_map(img, colour, 0) & sup
        yy, xx = np.nonzero(m)
        if not len(xx):
            return [], 0
        # connected components by simple label on the colour mask
        from scipy import ndimage
        lab, n = ndimage.label(m)
        cents = ndimage.center_of_mass(m, lab, range(1, n + 1))
        return [(round(cx, 2), round(cy, 2)) for cy, cx in cents], n

    tag_c, tag_n = centres(TAG)
    rework_c, rework_n = centres(REWORK)
    tie_c, tie_n = centres(TIE)

    print(f'== {serial} ==')
    print(' channel occupied cols:', (int(occ_cols.min()), int(occ_cols.max())),
          '-> mm', (round(occ_cols.min() * SCALE, 1), round((occ_cols.max() + 1) * SCALE, 1)))
    print(' continuous 40..130 missing cols:', missing)
    print(' guard-band blue px (throw-off):', guard_blue)
    print(' free-tail blue px outside channel:', int(free.sum()), 'cols:', free_cols[:3], '...', free_cols[-3:] if free_cols else [])
    print(' original tags:', tag_n, tag_c, ' rework tags:', rework_n, rework_c, ' ties:', tie_n, tie_c)

# side gauge thread/channel section
g = rgb('original-channel-side-gauge.png')
gm = mask('original-channel-side-mask.png')
for label, c in (('thread section', (42, 52, 124)), ('cavity', (234, 227, 214))):
    m = colour_map(g, c, 0) & gm
    yy, xx = np.nonzero(m)
    print(label, 'w_px', int(xx.max() - xx.min() + 1), 'h_px', int(yy.max() - yy.min() + 1),
          'w_mm', round((xx.max() - xx.min() + 1) * 0.02, 3), 'h_mm', round((yy.max() - yy.min() + 1) * 0.02, 3))

# work-card declared free tail geometry pause-18: (89,55)->(89,72)->(76,74)
declared = [(89, 55), (89, 72), (76, 74)]
print('declared free-tail length mm =', round(polyline_length(declared, SCALE), 2))
# tail segment only (below channel row 61): (89,61)->(89,72)->(76,74)
tail = [(89, 61), (89, 72), (76, 74)]
print('free tail below channel mm =', round(polyline_length(tail, SCALE), 2))
# rear travel available from 9.0 mm end to 14.0 mm design end
print('rear segment design travel mm =', round((140 - 90) * SCALE, 1))
# finished prefix length
print('confirmed prefix travel (4..9 mm) =', 5.0, 'mm; full design travel =', 11.0, 'mm')
