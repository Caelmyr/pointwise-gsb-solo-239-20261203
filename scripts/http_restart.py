"""HTTP-level walkthrough of the restart work order against a running service."""
import sys
sys.path.insert(0, '/opt/pointwise-env/site-packages')

import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:20642'
INPUTS = Path('/workspace/data/bobbin-restart-inputs')


def call(method, path, body=None, raw=None, ctype='application/json'):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = Request(BASE + path, data=data, method=method, headers={'Content-Type': ctype})
    try:
        with urlopen(req, timeout=30) as r:
            payload = r.read()
            return r.status, (json.loads(payload) if payload[:1] in (b'{', b'[') else payload)
    except HTTPError as e:
        return e.code, e.read()


def multipart(fields):
    boundary = '----stitchforge-boundary-7f3a'
    chunks = []
    for name, value in fields.items():
        if isinstance(value, tuple):
            filename, content = value
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                          f'Content-Type: application/octet-stream\r\n\r\n'.encode())
            chunks.append(content)
            chunks.append(b'\r\n')
        else:
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    chunks.append(f'--{boundary}--\r\n'.encode())
    return b''.join(chunks), f'multipart/form-data; boundary={boundary}'


status, ws = call('POST', '/api/workspaces', {'title': 'ST749 HTTP restart', 'location': 'class bench'})
assert status == 201, ws
wid = ws['id']


def upload(filename, mask=None, part='back', kind='sewn', scale=0.1):
    fields = {'name': filename, 'mm_per_pixel': str(scale), 'orientation': 'upright',
              'light_mode': 'reflected', 'specimen_kind': kind, 'specimen_part': part,
              'photo': (filename, (INPUTS / filename).read_bytes())}
    if mask:
        fields['support'] = (mask, (INPUTS / mask).read_bytes())
    raw, ctype = multipart(fields)
    code, out = call('POST', f'/api/workspaces/{wid}/captures', raw=raw, ctype=ctype)
    assert code == 201, (filename, code, out)
    return out['id']


order = upload('machine-order.stjson', part='front', kind='needle_file')
log = upload('pause-service-log.json', kind='reference')
gauge = upload('original-channel-side-gauge.png', mask='original-channel-side-mask.png', kind='reference', scale=0.02)
front = upload('pause-front.png', mask='front-mask.png', part='front', kind='design')
back18 = upload('pause-18-back.png', mask='pause-18-mask.png')

# Tool catalogue advertises the new operation.
code, tools = call('GET', '/api/tools')
assert code == 200 and 'needle-restart' in tools['tools']
print('tool registered:', tools['tools']['needle-restart']['title'],
      'min/max', tools['tools']['needle-restart']['minimum'], tools['tools']['needle-restart']['maximum'])

# Missing one required original must be rejected.
code, out = call('POST', f'/api/workspaces/{wid}/measure',
                 {'operation': 'needle-restart', 'captures': [order, back18, log, gauge], 'params': {}, 'save': False})
assert code == 400 and '5 to 5' in str(out), (code, out)
print('rejected too-few originals:', json.loads(out)['error'])

# Full long-splice work order, saved as a finding.
code, saved = call('POST', f'/api/workspaces/{wid}/measure',
                   {'operation': 'needle-restart', 'captures': [order, back18, log, gauge, front],
                    'params': {'restart_strategy': 'long-splice'}, 'save': True})
assert code == 201, (code, saved)
rid = saved['id']
rep = saved['report']
print('saved finding:', rid)
print(' ledger:', rep['machine_ledger']['last_confirmed_command_0_based'],
      rep['machine_ledger']['last_handed_to_machine_0_based'],
      'resume', rep['machine_ledger']['resume_at_command_0_based'])
print(' tail sealed?', rep['backside_evidence']['tail_sealed'],
      'free tail?', rep['backside_evidence']['free_tail']['present'],
      'guard throw-off?', rep['backside_evidence']['guard_throw_off'])
print(' gauge capacity:', rep['channel_gauge']['capacity_threads'],
      'thread mm:', rep['channel_gauge']['thread_section_width_mm'])
print(' planned actions:', [(a['id'], a['status']) for a in rep['restart_plan']['planned_actions']])

# Reopen: the saved finding is reproducible from the same originals and does not mutate history.
code, repro = call('POST', f'/api/results/{rid}/reproduce', {})
assert code == 200 and repro['match'], repro
print('reproduce match:', repro['match'])

# Needle document and SVG remain downloadable.
code, doc = call('GET', f'/api/results/{rid}/needle.stjson')
assert code == 200 and doc['schema'] == 'stitchforge-needle-v1' and len(doc['commands']) == 17
code, svg = call('GET', f'/api/results/{rid}/needle.svg')
assert code == 200 and b'data-command' in svg
print('needle doc + svg downloadable, commands =', len(doc['commands']))

# A second, different strategy on the sealed pause-37 records the prework blocker.
back37 = upload('pause-37-back.png', mask='pause-37-mask.png')
code, p37 = call('POST', f'/api/workspaces/{wid}/measure',
                 {'operation': 'needle-restart', 'captures': [order, back37, log, gauge, front],
                  'params': {'restart_strategy': 'long-splice'}, 'save': False})
assert code == 200
assert p37['report']['backside_evidence']['tail_sealed'] is True
assert p37['report']['strategy_options']['long_splice']['deliverable'] is False
print('pause-37 sealed; long-splice deliverable?',
      p37['report']['strategy_options']['long_splice']['deliverable'])
print(' prework:', p37['report']['restart_plan']['prework_checks'])
print('HTTP WALKTHROUGH OK')
