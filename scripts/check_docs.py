"""Check paired commands, numeric tables and local links.
检查双语命令、数值表与本地链接。
"""
from pathlib import Path
import re
root=Path(__file__).resolve().parents[1]
pairs=[(root/'README.md',root/'README.zh-CN.md')]
pairs += [(p,p.with_name(p.stem+'.zh-CN.md')) for p in (root/'docs').glob('*.md') if '.zh-CN.' not in p.name]
errors=[]
for en,zh in pairs:
    if not zh.exists():errors.append(str(zh));continue
    texts=[p.read_text(encoding='utf-8') for p in (en,zh)]
    code=[re.findall(r'```[^\n]*\n(.*?)```',t,re.S) for t in texts]
    if code[0]!=code[1]:errors.append('Commands: '+str(en))
    tables=[[re.findall(r'(?<![A-Za-z])[0-9]+(?:\.[0-9]+)?',line) for line in t.splitlines() if line.startswith('|')] for t in texts]
    if tables[0]!=tables[1]:errors.append('Numeric tables: '+str(en))
    for p,t in zip((en,zh),texts):
        for target in re.findall(r'\]\(([^)]+)\)',t):
            if '://' not in target and not target.startswith('#') and not (p.parent/target.split('#')[0]).exists():
                errors.append('Link: '+str(p)+' -> '+target)
if errors:raise SystemExit('\n'.join(errors))
print('PASS:',len(pairs),'paired documents')
