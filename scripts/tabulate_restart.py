"""Tabulate every supplied backside against both restart strategies."""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

import json
from pathlib import Path

sys.path.insert(0, '/workspace')
from stitchforge.frame import from_upload
from stitchforge.restart import restart

ROOT = Path('/workspace/data/bobbin-restart-inputs')


def frame(filename, mask=None, part='back', kind='sewn', scale=0.1):
    photo = (ROOT / filename).read_bytes()
    support = (ROOT / mask).read_bytes() if mask else None

    class Upload:
        def __init__(self, data, name):
            self.data = data
            self.filename = name

        def read(self, *args):
            return self.data

    return from_upload(Upload(photo, filename), {'name': filename, 'mm_per_pixel': scale,
                       'orientation': 'upright', 'light_mode': 'reflected',
                       'specimen_kind': kind, 'specimen_part': part},
                       support_upload=Upload(support, mask) if support else None)


order = frame('machine-order.stjson', part='front', kind='needle_file')
log = frame('pause-service-log.json', kind='reference')
gauge = frame('original-channel-side-gauge.png', mask='original-channel-side-mask.png',
              kind='reference', scale=0.02)
front = frame('pause-front.png', mask='front-mask.png', part='front', kind='design')
records = json.loads((ROOT / 'backside-source-records.json').read_text())['cases']

print(f"{'serial':<10} {'sealed':>6} {'tail':>5} {'continu':>7} {'guard':>5} {'tags':>4} {'ties':>4} {'longOK':>7} {'shortOK':>8} prework")
for case in records:
    back = frame(case['image'], mask=case['mask'])
    reports = {}
    for strategy in ('long-splice', 'short-splice'):
        report, _ = restart([order, back, log, gauge, front],
                            {'restart_strategy': strategy, 'blue_tolerance': 8})
        reports[strategy] = report
    ev = reports['long-splice']['backside_evidence']
    long_ok = reports['long-splice']['strategy_options']['long_splice']['deliverable']
    short_ok = reports['short-splice']['strategy_options']['short_splice']['deliverable']
    pre = len(reports['long-splice']['restart_plan']['prework_checks'])
    print(f"{case['serial']:<10} {str(ev['tail_sealed']):>6} {str(ev['free_tail']['present']):>5} "
          f"{str(ev['continuous_across_band']):>7} {str(ev['guard_throw_off']):>5} "
          f"{len(ev['original_material_tags']):>4} {len(ev['seal_markers']):>4} "
          f"{str(long_ok):>7} {str(short_ok):>8} {pre}")
