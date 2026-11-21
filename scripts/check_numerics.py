"""Reject numerical source changes from the accepted research baseline.
拒绝相对已验收研究基线的数值源码变化，仅归一化换行。
"""
from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parents[1]
data=json.loads((root/'validation/numerical-baseline.json').read_text())
for name,expected in data['files'].items():
    actual=hashlib.sha256((root/name).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
    if actual!=expected:raise SystemExit('Numerical source changed: '+name)
print('PASS:',len(data['files']),'numerical sources')
