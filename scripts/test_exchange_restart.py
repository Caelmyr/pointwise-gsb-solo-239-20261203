"""Verify a saved restart finding survives exchange export and restore, and that
reopening never rewrites historical stitch state."""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

import io
import json
import tempfile
from pathlib import Path

sys.path.insert(0, '/workspace')
from stitchforge.web import create_app

INPUTS = Path('/workspace/data/bobbin-restart-inputs')


def upload(client, wid, filename, mask=None, part='back', kind='sewn', scale=0.1):
    data = {'name': filename, 'mm_per_pixel': str(scale), 'orientation': 'upright',
            'light_mode': 'reflected', 'specimen_kind': kind, 'specimen_part': part,
            'photo': (io.BytesIO((INPUTS / filename).read_bytes()), filename)}
    if mask:
        data['support'] = (io.BytesIO((INPUTS / mask).read_bytes()), mask)
    r = client.post(f'/api/workspaces/{wid}/captures', data=data, content_type='multipart/form-data')
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()['id']


def main():
    app = create_app(tempfile.mkdtemp())
    c = app.test_client()
    wid = c.post('/api/workspaces', json={'title': 'exchange restart'}).get_json()['id']
    order = upload(c, wid, 'machine-order.stjson', part='front', kind='needle_file')
    log = upload(c, wid, 'pause-service-log.json', kind='reference')
    gauge = upload(c, wid, 'original-channel-side-gauge.png', mask='original-channel-side-mask.png',
                   kind='reference', scale=0.02)
    front = upload(c, wid, 'pause-front.png', mask='front-mask.png', part='front', kind='design')
    back = upload(c, wid, 'pause-18-back.png', mask='pause-18-mask.png')

    saved = c.post(f'/api/workspaces/{wid}/measure',
                   json={'operation': 'needle-restart', 'captures': [order, back, log, gauge, front],
                         'params': {'restart_strategy': 'long-splice'}, 'save': True}).get_json()
    rid = saved['id']

    def substance(report):
        clone = dict(report)
        clone.pop('captures', None)
        return json.dumps(clone, sort_keys=True)

    original_report = substance(saved['report'])

    # Export the finding with originals.
    bundle = c.post(f'/api/workspaces/{wid}/exchange',
                    json={'results': [rid], 'include_captures': True}).data
    assert bundle[:2] == b'PK'

    # Verify the bundle independently.
    verify = c.post('/api/exchange/verify',
                    data={'bundle': (io.BytesIO(bundle), 'bundle.zip')},
                    content_type='multipart/form-data').get_json()
    assert verify['results'] and all(
        item.get('fingerprint_match', True) for item in verify.get('results', []))
    print('bundle verified, results:', len(verify['results']))

    # Restore into a second, separate workspace.
    restored = c.post('/api/exchange/restore',
                      data={'bundle': (io.BytesIO(bundle), 'bundle.zip'), 'survey_title': 'restored restart'},
                      content_type='multipart/form-data').get_json()
    new_ws = restored['survey']['id'] if 'survey' in restored else restored['id']
    results = c.get(f'/api/workspaces/{new_ws}/results').get_json()['results']
    assert len(results) == 1 and results[0]['operation'] == 'needle-restart'
    new_id = results[0]['id']
    # Capture ids are regenerated on restore; compare the substantive report content.
    assert substance(results[0]['report']) == original_report
    print('restored report content identical; new result id differs:', new_id != rid)

    # Reproduce against the restored originals: must match, proving reopen/recompute
    # works while the stored historical report is untouched.
    repro = c.post(f'/api/results/{new_id}/reproduce', json={}).get_json()
    assert repro['match'] is True
    again = c.get(f'/api/results/{new_id}').get_json()
    assert substance(again['report']) == original_report
    assert again['report']['restart_plan']['physical_actions_completed'] == 0
    print('reproduce match after restore; completed actions still 0; history unchanged')

    # Swap in the returned continuous backside (return-62) as a new return piece and
    # recompute a separate finding: the original pause-18 finding remains intact.
    back62 = upload(c, wid, 'return-62-back.png', mask='return-62-mask.png')
    second = c.post(f'/api/workspaces/{wid}/measure',
                    json={'operation': 'needle-restart', 'captures': [order, back62, log, gauge, front],
                          'params': {'restart_strategy': 'long-splice'}, 'save': True}).get_json()
    assert second['id'] != rid
    first_again = c.get(f'/api/results/{rid}').get_json()
    assert substance(first_again['report']) == original_report
    assert second['report']['backside_evidence']['continuous_across_band'] is True
    print('new return piece recomputed separately; original finding untouched')
    print('EXCHANGE ROUND-TRIP OK')


if __name__ == '__main__':
    main()
