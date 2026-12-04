"""End-to-end exercise of the bobbin restart work order via the Flask test client.

Runs entirely in a throwaway data directory; no network, no machine commands.
Run with isolated Python; trusted site-packages are inserted explicitly.
"""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

import io
import json
import tempfile
from pathlib import Path

INPUTS = Path('/workspace/data/bobbin-restart-inputs')
sys.path.insert(0, '/workspace')

from stitchforge.web import create_app  # noqa: E402


def upload(client, workspace, filename, mask=None, part='back', kind='sewn', scale=0.1):
    data = {
        'name': filename,
        'mm_per_pixel': str(scale),
        'orientation': 'upright',
        'light_mode': 'reflected',
        'specimen_kind': kind,
        'specimen_part': part,
        'photo': (io.BytesIO((INPUTS / filename).read_bytes()), filename),
    }
    if mask:
        data['support'] = (io.BytesIO((INPUTS / mask).read_bytes()), mask)
    resp = client.post(f'/api/workspaces/{workspace}/captures', data=data,
                       content_type='multipart/form-data')
    assert resp.status_code == 201, (filename, resp.status_code, resp.get_data(as_text=True))
    return resp.get_json()['id']


def measure(client, workspace, operation, captures, params=None, save=False):
    resp = client.post(f'/api/workspaces/{workspace}/measure',
                       json={'operation': operation, 'captures': captures,
                             'params': params or {}, 'save': save})
    assert resp.status_code in (200, 201), (operation, resp.status_code, resp.get_data(as_text=True))
    return resp.get_json()


def main():
    tmp = tempfile.mkdtemp(prefix='stitchforge-restart-')
    app = create_app(tmp)
    client = app.test_client()
    ws = client.post('/api/workspaces', json={'title': 'ST749 restart', 'location': 'class bench'}).get_json()
    wid = ws['id']

    order = upload(client, wid, 'machine-order.stjson', part='front', kind='needle_file')
    log = upload(client, wid, 'pause-service-log.json', part='back', kind='reference')
    front = upload(client, wid, 'pause-front.png', mask='front-mask.png', part='front', kind='design')
    gauge = upload(client, wid, 'original-channel-side-gauge.png',
                   mask='original-channel-side-mask.png', part='back', kind='reference', scale=0.02)
    back_ids = {}
    records = json.loads((INPUTS / 'backside-source-records.json').read_text())['cases']
    for case in records:
        back_ids[case['serial']] = upload(client, wid, case['image'], mask=case['mask'])

    # 1. Ordered needle replay of the stopped machine order (fraction matching 7/17).
    replay = measure(client, wid, 'needle-replay', [order],
                     {'replay_fraction': 7 / 17}, save=True)
    print('REPLAY shown/total:', replay['report']['statistics'], 'last:', replay['report']['last_needle'])

    results = {}
    for serial in ['pause-18', 'pause-37', 'return-21', 'return-34', 'return-58',
                   'return-62', 'return-76', 'return-91']:
        for strategy in ('long-splice', 'short-splice'):
            report = measure(
                client, wid, 'needle-restart',
                [order, back_ids[serial], log, gauge, front],
                {'restart_strategy': strategy}, save=(serial == 'pause-18' and strategy == 'long-splice'),
            )['report']
            results[(serial, strategy)] = report

    # Assertions against the independently computed evidence.
    p18 = results[('pause-18', 'long-splice')]
    led = p18['machine_ledger']
    assert led['last_confirmed_command_0_based'] == 6
    assert led['last_handed_to_machine_0_based'] == 10
    assert led['resume_at_command_0_based'] == 7
    assert led['resume_at_position_mm'] == [7.0, 5.0]
    assert led['handed_commands_are_not_completion_evidence'] is True
    ev = p18['backside_evidence']
    assert ev['registration_feet_supported'] is True
    assert ev['tail_sealed'] is False and ev['free_tail']['present'] is True
    assert ev['guard_throw_off'] is True
    assert len(ev['original_material_tags']) == 2 and not ev['replacement_material_tags']
    assert ev['channel_continuity_missing_cols_px'][0] == 90
    assert p18['channel_gauge']['capacity_threads'] == 1
    assert p18['front_cross_check']['front_within_confirmed_prefix'] is True
    assert p18['restart_plan']['physical_actions_completed'] == 0
    assert all(a['status'] == 'planned' for a in p18['restart_plan']['planned_actions'])
    assert p18['strategy_options']['long_splice']['deliverable'] is True

    p37 = results[('pause-37', 'long-splice')]
    assert p37['backside_evidence']['tail_sealed'] is True
    assert p37['backside_evidence']['free_tail']['present'] is False
    assert len(p37['backside_evidence']['seal_markers']) == 1
    assert p37['strategy_options']['long_splice']['deliverable'] is False
    assert any('free tail' in c for c in p37['restart_plan']['prework_checks'])

    r21s = results[('return-21', 'short-splice')]
    assert len(r21s['backside_evidence']['seal_markers']) == 2
    assert r21s['strategy_options']['short_splice']['deliverable'] is True
    r34 = results[('return-34', 'short-splice')]
    assert r34['backside_evidence']['guard_throw_off'] is True
    assert r34['strategy_options']['short_splice']['guard_throw_off_must_be_cleared'] is True
    assert any('guard-band throw-off' in c for c in r34['restart_plan']['prework_checks'])
    r58 = results[('return-58', 'short-splice')]
    assert r58['backside_evidence']['channel_unreadable_cols_px'] == []  # mask zeros are guard band
    assert r58['backside_evidence']['guard_band_supported_pixels'] < (44 * 15)
    r91 = results[('return-91', 'long-splice')]
    assert 84 in r91['backside_evidence']['channel_unreadable_cols_px']
    assert any('Re-photograph' in c for c in r91['restart_plan']['prework_checks'])
    r62 = results[('return-62', 'long-splice')]
    assert r62['backside_evidence']['continuous_across_band'] is True
    assert len(r62['backside_evidence']['replacement_material_tags']) == 2
    r76 = results[('return-76', 'long-splice')]
    assert r76['backside_evidence']['continuous_across_band'] is False

    # Saved finding: reproduce must match, needle document downloadable, no history rewrite.
    saved = client.get(f"/api/workspaces/{wid}/results").get_json()['results']
    restart_saved = [r for r in saved if r['operation'] == 'needle-restart']
    assert len(restart_saved) == 1
    rid = restart_saved[0]['id']
    rep = client.post(f'/api/results/{rid}/reproduce', json={}).get_json()
    assert rep['match'] is True
    doc = client.get(f'/api/results/{rid}/needle.stjson')
    assert doc.status_code == 200 and doc.get_json()['schema'] == 'stitchforge-needle-v1'
    svg = client.get(f'/api/results/{rid}/needle.svg')
    assert svg.status_code == 200
    view = client.get(f'/api/results/{rid}/view.png')
    assert view.status_code == 200 and view.data[:8] == b'\x89PNG\r\n\x1a\n'
    layers = client.get(f'/api/results/{rid}/layers').get_json()['layers']
    assert {'path', 'gaps', 'uncertain'} <= set(layers)

    print('ALL ASSERTIONS PASSED')
    print('saved restart id:', rid)
    print(json.dumps({
        'pause-18 long-splice deliverable': p18['strategy_options']['long_splice']['deliverable'],
        'pause-37 long-splice deliverable': p37['strategy_options']['long_splice']['deliverable'],
        'return-21 short deliverable': r21s['strategy_options']['short_splice']['deliverable'],
        'return-34 short deliverable': r34['strategy_options']['short_splice']['deliverable'],
        'return-62 long deliverable': r62['strategy_options']['long_splice']['deliverable'],
        'return-76 long deliverable': r76['strategy_options']['long_splice']['deliverable'],
        'return-91 unreadable cols': r91['backside_evidence']['channel_unreadable_cols_px'],
    }, indent=2))


if __name__ == '__main__':
    main()
