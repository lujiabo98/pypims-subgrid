"""Check paired commands, numeric tables and local links.
检查双语命令、数值表与本地链接。
"""
from pathlib import Path
import re
import hashlib,json
root=Path(__file__).resolve().parents[1]
pairs=[(root/'README.md',root/'README.zh-CN.md')]
pairs += [(p,p.with_name(p.stem+'.zh-CN.md')) for p in (root/'docs').glob('*.md') if '.zh-CN.' not in p.name]
errors=[]
for en,zh in pairs:
    if not zh.exists():errors.append(str(zh));continue
    texts=[p.read_text(encoding='utf-8') for p in (en,zh)]
    for p,other,t,label in ((en,zh,texts[0],'简体中文'),(zh,en,texts[1],'English')):
        match=re.search(r'\['+label+r'\]\(([^)]+)\)',t)
        if not match or (p.parent/match[1]).resolve()!=other.resolve():errors.append('Language link: '+str(p))
    code=[re.findall(r'```[^\n]*\n(.*?)```',t,re.S) for t in texts]
    if code[0]!=code[1]:errors.append('Commands: '+str(en))
    tables=[[re.findall(r'(?<![A-Za-z])[0-9]+(?:\.[0-9]+)?',line) for line in t.splitlines() if line.startswith('|')] for t in texts]
    if tables[0]!=tables[1]:errors.append('Numeric tables: '+str(en))
    for p,t in zip((en,zh),texts):
        for target in re.findall(r'\]\(([^)]+)\)',t):
            if '://' not in target and not target.startswith('#') and not (p.parent/target.split('#')[0]).exists():
                errors.append('Link: '+str(p)+' -> '+target)
baseline=root/'docs/figures/carlisle/baseline-data.json'
if baseline.exists():
    data=json.loads(baseline.read_text(encoding='utf-8'))
    for name,sha in data['figures'].items():
        p=baseline.parent/name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:errors.append('Figure source hash: '+name)
    for language in ('en','zh-CN'):
        text=(root/'docs'/('carlisle.md' if language=='en' else 'carlisle.zh-CN.md')).read_text(encoding='utf-8')
        for row in data['rows']:
            expected='| %d | %d | %.6f | %.6f | %.6f |'%(row['dx'],row['coarsening'],row['rmse_all_m'],row['bias_sg_minus_hf_m'],row['csi'])
            if expected not in text:errors.append('Carlisle numeric provenance: '+language+' '+str(row['dx']))
if errors:raise SystemExit('\n'.join(errors))
print('PASS:',len(pairs),'paired documents')
