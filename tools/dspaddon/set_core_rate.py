"""Set the ADAU145x core rate of a SigmaStudio .dspproj (HiFiBerry DSP add-on v15 layout).

Register values (checked on a DSP add-on):
  48 kHz : START_PULSE 2    96 kHz : START_PULSE 3 (v15 default)    192 kHz : START_PULSE 4
  ASRC_OUT_RATE0/1/7 = 5 ("follow the core") for 48/192;  v15 default 6/1/1 kept for 96.
Also sets every algorithm's `fs` member (used by SigmaStudio for coefficient design and the load report).

usage: set_core_rate.py <in.dspproj> <out.dspproj> <48|96|192>
"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import nrbf

src, dst, rate = sys.argv[1], sys.argv[2], int(sys.argv[3])
REGS = {48: {'START_PULSE': 2, 'ASRC_OUT_RATE0': 5, 'ASRC_OUT_RATE1': 5, 'ASRC_OUT_RATE7': 5},
        96: {'START_PULSE': 3, 'ASRC_OUT_RATE0': 6, 'ASRC_OUT_RATE1': 1, 'ASRC_OUT_RATE7': 1},
        192: {'START_PULSE': 4, 'ASRC_OUT_RATE0': 5, 'ASRC_OUT_RATE1': 5, 'ASRC_OUT_RATE7': 5}}[rate]

data = open(src, 'rb').read()
recs = nrbf.parse(data)
assert nrbf.write(recs) == data, 'round-trip not lossless - refusing to edit'
by_id = {r.oid: r for r in nrbf.walk(recs) if getattr(r, 'oid', None)}

def deref(v):
    if v[0] != 'R': return None
    t = v[1]
    return by_id.get(t.ref) if t.kind == 9 else t

# 1) register snapshots: RegisterSnapShot{Info: RegisterSnapInfo{LabelName}, Value, ValueBit}
done = {}
for r in nrbf.walk(recs):
    if r.kind in (1, 4, 5) and r.meta['name'] == 'Analog.FixInt.RegisterSnapShot':
        d = dict(zip(r.meta['members'], range(len(r.values))))
        info = deref(r.values[d['Info']])
        lab = deref(info.values[info.meta['members'].index('LabelName')])
        name = lab.s if lab is not None and lab.kind == 6 else None
        if name in REGS:
            i = d['Value']; kind, ptype, old = r.values[i]
            assert kind == 'P', (name, r.values[i])
            r.values[i] = ('P', ptype, REGS[name])
            done.setdefault(name, []).append((old, REGS[name]))
missing = set(REGS) - set(done)
assert not missing, f'registers not found: {missing}'

# 2) every algorithm's fs member (Double)
fs_changed = 0; fs_seen = set()
for r in nrbf.walk(recs):
    if r.kind in (1, 4, 5) and 'fs' in r.meta['members']:
        i = r.meta['members'].index('fs'); v = r.values[i]
        if v[0] == 'P' and v[1] == nrbf.P_DBL:
            fs_seen.add(v[2])
            if v[2] != float(rate * 1000): r.values[i] = ('P', nrbf.P_DBL, float(rate * 1000)); fs_changed += 1

# 3) document default rate (basis of the compiler's "% Fs=" load report and of new blocks)
for r in nrbf.walk(recs):
    if r.kind in (1, 4, 5) and r.meta['name'] == 'SStudio.DesignDoc' and 'defaultfs' in r.meta['members']:
        i = r.meta['members'].index('defaultfs'); k, t, old = r.values[i]
        r.values[i] = ('P', t, type(old)(rate * 1000)); print(f'DesignDoc.defaultfs: {old} -> {rate * 1000}')

out = nrbf.write(recs)
open(dst, 'wb').write(out)
for k, v in sorted(done.items()): print(f'{k}: ' + ', '.join(f'{a}->{b}' for a, b in v))
print(f'fs: {fs_changed} algorithms set to {rate * 1000} (values seen before: {sorted(fs_seen)})')
print(f'wrote {dst} ({len(out)} bytes)')
