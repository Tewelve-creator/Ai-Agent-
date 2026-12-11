#!/bin/bash
rm -f /home/mendelpeas/ai-work/ai-agent/scripts/ppt_finalize.sh

python3 - <<'PY'
import zipfile, re
P='/home/mendelpeas/ai-work/ai-agent/exports/代码导航.pptx'
with zipfile.ZipFile(P) as z:
    sx=z.read('ppt/slides/slide1.xml').decode('utf-8')
    rels=z.read('ppt/slides/_rels/slide1.xml.rels').decode('utf-8')
acts=re.findall(r'action="([^"]*)"', sx)
tgts=re.findall(r'Target="([^"]*ai-nav[^"]*)"', rels)
texts=re.findall(r'<a:t>([^<]*)</a:t>', sx)
print('ACTION :', acts)
print('TARGET :', tgts)
print('TEXTS  :', [t for t in texts if t.strip()])
PY

echo "--- desktop bat ---"
ls -1 /mnt/c/Users/MendelPeas/Desktop/ | grep -i 'nav\|导航' || echo none