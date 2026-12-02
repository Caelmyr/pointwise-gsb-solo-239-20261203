"""Exercise the ordinary source/needle endpoints, persistence and actual downloads."""
import hashlib
import json


def verify(call):
    def request(method,path,body=None):
        status,raw=call(method,path,body)
        if status>=400:
            raise RuntimeError(str((path,status,raw[:500])))
        if raw[:1] in (b'{',b'['):
            return json.loads(raw)
        return raw
    workspace=request('POST','/api/workspaces/demo',{})
    root='/api/workspaces/'+workspace['id']
    captures=request('GET',root)['captures']
    def find(text):
        return next(c['id'] for c in captures if text in c['measurement']['name'])
    source=find('Original synthetic design')
    returned=find('Independent original needle')
    sewn=find('Independent synthetic sewn')
    tools=request('GET','/api/tools')['tools']
    operations=list(tools)[:17]
    checks={};saved={}
    for op in operations:
        sources=[source,returned] if op=='needle-repeat' else [source,sewn] if op=='sewn-repeat' else [source]
        result=request('POST',root+'/measure',{'operation':op,'captures':sources,'params':{},'save':True})
        checks[op]=result['report'].get('statistics',result['report'])
        saved[op]=result['id']
        assert request('POST','/api/results/'+result['id']+'/reproduce',{})['match']
    assert checks['tatami']['stitches']==144
    assert checks['satin']['stitches']>20
    assert checks['underlay']['jumps']==1
    assert checks['needle-repeat']['matches']
    assert checks['sewn-repeat']['different_pixels']==0
    assert checks['needle-geometry']['sewn_spans_crossing_unobserved_source']==0
    base='/api/results/'+saved['tatami']
    needle=request('GET',base+'/needle.stjson')
    assert needle['schema']=='stitchforge-needle-v1' and len(needle['commands'])==188
    svg=request('GET',base+'/needle.svg')
    assert b'width="40.0mm"' in svg and b'data-command="stitch"' in svg
    image=request('GET',base+'/view.png')
    assert image[:8]==b'\x89PNG\r\n\x1a\n'
    return {'workspace':workspace['id'],'sources':{'design':source,'returned':returned,'sewn':sewn},
            'checks':checks,'saved':saved,'needle_commands':len(needle['commands']),
            'svg_sha256':hashlib.sha256(svg).hexdigest(),'image_sha256':hashlib.sha256(image).hexdigest()}


if __name__=='__main__':
    from urllib.request import Request,urlopen
    from urllib.error import HTTPError
    import sys
    base=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:20642'
    def call(method,path,body=None):
        data=json.dumps(body).encode() if body is not None else None
        req=Request(base+path,data=data,method=method,headers={'Content-Type':'application/json'})
        try:
            with urlopen(req,timeout=60) as response:return response.status,response.read()
        except HTTPError as error:return error.code,error.read()
    print(json.dumps(verify(call),indent=2))
