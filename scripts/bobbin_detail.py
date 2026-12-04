"""Deeper geometry checks: masks, free tail, side gauge, front extents."""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(sys.argv[1])

def rgb(name):
    return np.asarray(Image.open(ROOT / name).convert('RGB'))

def mask(name):
    return np.asarray(Image.open(ROOT / name).convert('L')) >= 128

def near(a, t, tol=0):
    return np.all(np.abs(a.astype(np.int16) - np.asarray(t, dtype=np.int16)) <= tol, axis=2)

BLUE = (48, 60, 125)

# 1. Where are the mask zeros?
for serial in ('return-58', 'return-91'):
    m = mask(f'{serial}-mask.png')
    ys, xs = np.nonzero(~m)
    print(serial, 'mask-zero n=', len(xs),
          'x-range', (xs.min(), xs.max()), 'y-range', (ys.min(), ys.max()))
    # column-wise zero counts
    cols = {}
    for x in xs:
        cols[x] = cols.get(x, 0) + 1
    print('  zero columns:', dict(sorted(cols.items())))
    # does the zero region overlap the channel band rows49-61 or tie rows 65-69?
    print('  zeros inside channel band (rows49-61):', int(((~m)[49:62, :]).sum()))
    print('  zeros inside tie rows 65-69:', int(((~m)[65:70, :]).sum()))

# 2. pause-18 free-tail geometry: blue pixels below row 61
p18 = rgb('pause-18-back.png')
blue18 = near(p18, BLUE, 8)
ys, xs = np.nonzero(blue18)
below = [(int(x), int(y)) for x, y in zip(xs, ys) if y >= 62]
print('\npause-18 blue pixels at rows >=62:', sorted(below))
# column-wise blue rows
for c in range(70, 95):
    rows = np.nonzero(blue18[:, c])[0]
    if len(rows):
        print('  col', c, 'blue rows', rows.tolist())

# 3. side gauge
g = rgb('original-channel-side-gauge.png')
gm = mask('original-channel-side-mask.png')
print('\nside gauge shape', g.shape, 'mask zeros', int((~gm).sum()))
flat = g.reshape(-1, 3)
cols, counts = np.unique(flat, axis=0, return_counts=True)
for c, n in sorted(zip(cols, counts), key=lambda z: -z[1]):
    yy, xx = np.nonzero(np.all(g == c, axis=2))
    print('  colour', tuple(c), 'n=', int(n), 'x', (int(xx.min()), int(xx.max())),
          'y', (int(yy.min()), int(yy.max())))

# 4. front line extents
for name in ('pause-front.png', 'finished-front.png'):
    f = rgb(name)
    fm = mask(name.replace('.png', '-mask.png'))
    b = near(f, BLUE, 8) & fm
    yy, xx = np.nonzero(b)
    print('\n', name, 'blue n=', len(xx), 'x', (int(xx.min()), int(xx.max())),
          'y', (int(yy.min()), int(yy.max())))
