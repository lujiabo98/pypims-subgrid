"""Reject numerical source changes from the accepted research baseline.
拒绝相对已验收研究基线的数值源码变化，仅归一化换行。
"""
from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parents[1]
data=json.loads((root/'validation/numerical-baseline.json').read_text(encoding='utf-8'))
patches=data.get('output_only_patches',{})
if not set(patches).issubset(data['files']):raise SystemExit('Unknown output patch source')
for name,expected in data['files'].items():
    raw=(root/name).read_bytes().replace(b'\r\n',b'\n')
    if name in patches:
        patch=patches[name];before=patch['before'].encode('utf-8');after=patch['after'].encode('utf-8')
        if raw.count(after)!=1:raise SystemExit('Declared output patch missing: '+name)
        raw=raw.replace(after,before,1)
    if hashlib.sha256(raw).hexdigest()!=expected:raise SystemExit('Numerical source changed outside declared output patch: '+name)
print('PASS:',len(data['files'])-len(patches),'unchanged numerical sources;',len(patches),'exact output-only patches')
