"""Switch every "Second Order > Single Precision > Multichannel" filter bank (algorithm ADICtrls.EQS300MultiS)
in a SigmaStudio .dspproj to the double-precision variant (ADICtrls.EQGenFilterDPS300Alg), keeping cell
names, stage counts, stage settings, pins and wiring.

Both algorithm classes serialize the same 11 members (cell, text, algcellidx, dspname, rep, pins, fs,
blocksize, coreid, tunable, repM) and the cells' per-stage UI keys are identical (checked against a GUI-made
double-precision block), so only the class name and the instance name prefix change.

usage: to_double_precision.py <in.dspproj> <out.dspproj>
"""
import re, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import nrbf

SP, DP = 'ADICtrls.EQS300MultiS', 'ADICtrls.EQGenFilterDPS300Alg'
MEMBERS = ['cell', 'text', 'algcellidx', 'dspname', 'rep', 'pins', 'fs', 'blocksize', 'coreid', 'tunable', 'repM']

src, dst = sys.argv[1], sys.argv[2]
data = open(src, 'rb').read()
recs = nrbf.parse(data)
assert nrbf.write(recs) == data, 'round-trip not lossless - refusing to edit'

defs = [r for r in nrbf.walk(recs) if r.kind in (4, 5) and r.meta['name'] == SP]
if any(r.kind in (4, 5) and r.meta['name'] == DP for r in nrbf.walk(recs)):
    sys.exit('project already contains the double-precision class; start from an all-single-precision file')
assert len(defs) == 1, f'expected one class definition of {SP}, found {len(defs)}'
d = defs[0]
assert d.meta['members'] == MEMBERS, d.meta['members']
d.meta['name'] = DP                                   # every instance (ClassWithId) shares this metadata

instances = [r for r in nrbf.walk(recs) if r.kind in (1, 4, 5) and r.meta is d.meta]
renamed = 0
for r in nrbf.walk(recs):
    if r.kind == 6:
        m = re.fullmatch(r'EQS300MultiS(\d+)', r.s)
        if m: r.s = 'EQGenFilterDPS300Alg' + m.group(1); renamed += 1
out = nrbf.write(recs)
open(dst, 'wb').write(out)
print(f'{len(instances)} filter-bank algorithms switched to double precision, {renamed} instance names renamed')
print(f'wrote {dst} ({len(out)} bytes, input {len(data)})')
