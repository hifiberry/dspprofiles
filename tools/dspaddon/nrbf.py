"""Minimal lossless MS-NRBF (.NET BinaryFormatter) reader/writer for SigmaStudio .dspproj files.

parse(bytes) -> Stream with .records (list of Record). Each record keeps its decoded fields;
write(stream) re-encodes them. Round-trip of an unmodified file must be byte-identical
(checked by `python nrbf.py roundtrip <file>`).
Spec: [MS-NRBF] https://learn.microsoft.com/openspecs/windows_protocols/ms-nrbf
"""
import struct, sys

# PrimitiveTypeEnumeration
P_BOOL, P_BYTE, P_CHAR, P_DEC, P_DBL, P_I16, P_I32, P_I64, P_SBYTE, P_SNG, P_TS, P_DT, P_U16, P_U32, P_U64, P_NULL, P_STR = \
    1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18
PFMT = {P_BOOL: '<?', P_BYTE: '<B', P_DBL: '<d', P_I16: '<h', P_I32: '<i', P_I64: '<q', P_SBYTE: '<b',
        P_SNG: '<f', P_TS: '<q', P_DT: '<Q', P_U16: '<H', P_U32: '<I', P_U64: '<Q'}
# BinaryTypeEnumeration
B_PRIM, B_STR, B_OBJ, B_SYSCLASS, B_CLASS, B_OBJARR, B_STRARR, B_PRIMARR = range(8)


class Reader:
    def __init__(self, b): self.b = b; self.p = 0
    def u8(self): v = self.b[self.p]; self.p += 1; return v
    def i32(self): v = struct.unpack_from('<i', self.b, self.p)[0]; self.p += 4; return v
    def lps(self):
        n = 0; shift = 0
        while True:
            c = self.u8(); n |= (c & 0x7F) << shift; shift += 7
            if not c & 0x80: break
        s = self.b[self.p:self.p + n].decode('utf-8'); self.p += n; return s
    def prim(self, t):
        if t == P_STR: return self.lps()
        if t == P_CHAR:  # UTF-8 encoded char
            c = self.b[self.p]; n = 1 if c < 0x80 else 2 if c < 0xE0 else 3 if c < 0xF0 else 4
            s = self.b[self.p:self.p + n].decode('utf-8'); self.p += n; return s
        if t == P_DEC: return self.lps()
        f = PFMT[t]; v = struct.unpack_from(f, self.b, self.p)[0]; self.p += struct.calcsize(f); return v


class Writer:
    def __init__(self): self.out = bytearray()
    def u8(self, v): self.out.append(v)
    def i32(self, v): self.out += struct.pack('<i', v)
    def lps(self, s):
        b = s.encode('utf-8'); n = len(b)
        while True:
            c = n & 0x7F; n >>= 7
            if n: self.out.append(c | 0x80)
            else: self.out.append(c); break
        self.out += b
    def prim(self, t, v):
        if t in (P_STR, P_DEC): return self.lps(v)
        if t == P_CHAR: self.out += v.encode('utf-8'); return
        self.out += struct.pack(PFMT[t], v)


class Rec:
    """Generic record: kind + dict of fields. For class records, .values holds member values
    (primitive python values or nested Rec for inline records / MemberReference etc.)."""
    def __init__(self, kind, **kw): self.kind = kind; self.__dict__.update(kw)
    def __repr__(self): return f'Rec({self.kind},{ {k: v for k, v in self.__dict__.items() if k not in ("values", "kind")} })'


class Parser:
    def __init__(self, b):
        self.r = Reader(b)
        self.classes = {}  # object id -> class metadata (for ClassWithId)
        self.records = []

    def read_member_type_info(self, n):
        bts = [self.r.u8() for _ in range(n)]
        extra = []
        for bt in bts:
            if bt in (B_PRIM, B_PRIMARR): extra.append(self.r.u8())
            elif bt == B_SYSCLASS: extra.append(self.r.lps())
            elif bt == B_CLASS: extra.append((self.r.lps(), self.r.i32()))
            else: extra.append(None)
        return bts, extra

    def read_values(self, meta):
        vals = []
        for bt, ex in zip(meta['btypes'], meta['extra']):
            if bt == B_PRIM: vals.append(('P', ex, self.r.prim(ex)))
            else:
                rec = self.read_record()
                vals.append(('R', rec))
                # null-multiple records count for several members
                if rec.kind in (13, 14):
                    pass
        return vals

    def read_record(self):
        r = self.r; k = r.u8()
        if k == 0:
            return Rec(0, root=r.i32(), header=r.i32(), major=r.i32(), minor=r.i32())
        if k == 12:
            return Rec(12, lib=r.i32(), name=r.lps())
        if k in (4, 5, 2, 3):
            oid = r.i32(); name = r.lps(); n = r.i32(); members = [r.lps() for _ in range(n)]
            meta = {'name': name, 'members': members}
            if k in (4, 5):
                bts, extra = self.read_member_type_info(n); meta['btypes'] = bts; meta['extra'] = extra
            lib = r.i32() if k in (3, 5) else None
            meta['lib'] = lib; meta['kind'] = k
            self.classes[oid] = meta
            rec = Rec(k, oid=oid, meta=meta)
            if k in (4, 5): rec.values = self.read_class_values(meta)
            else: raise NotImplementedError('ClassWithMembers without types not supported')
            return rec
        if k == 1:
            oid = r.i32(); mid = r.i32(); meta = self.classes[mid]
            self.classes[oid] = meta
            rec = Rec(1, oid=oid, mid=mid, meta=meta)
            rec.values = self.read_class_values(meta)
            return rec
        if k == 6: return Rec(6, oid=r.i32(), s=r.lps())
        if k == 9: return Rec(9, ref=r.i32())
        if k == 10: return Rec(10)
        if k == 13: return Rec(13, n=r.u8())
        if k == 14: return Rec(14, n=r.i32())
        if k == 11: return Rec(11)
        if k == 8:
            t = r.u8(); return Rec(8, t=t, v=r.prim(t))
        if k == 15:
            oid = r.i32(); n = r.i32(); t = r.u8()
            if t == P_BYTE: data = bytes(r.b[r.p:r.p + n]); r.p += n
            else: data = [r.prim(t) for _ in range(n)]
            return Rec(15, oid=oid, n=n, t=t, data=data)
        if k in (16, 17):
            oid = r.i32(); n = r.i32()
            return Rec(k, oid=oid, n=n, items=self.read_items(n))
        if k == 7:
            oid = r.i32(); atype = r.u8(); rank = r.i32(); lens = [r.i32() for _ in range(rank)]
            lbs = [r.i32() for _ in range(rank)] if atype in (3, 4, 5) else None
            bt = r.u8()
            ex = r.u8() if bt in (B_PRIM, B_PRIMARR) else r.lps() if bt == B_SYSCLASS else (r.lps(), r.i32()) if bt == B_CLASS else None
            total = 1
            for L in lens: total *= L
            rec = Rec(7, oid=oid, atype=atype, rank=rank, lens=lens, lbs=lbs, bt=bt, ex=ex)
            if bt == B_PRIM: rec.items = [('P', ex, r.prim(ex)) for _ in range(total)]
            else: rec.items = self.read_items(total)
            return rec
        raise ValueError(f'unknown record type {k} at {r.p - 1}')

    def read_items(self, total):
        items = []; got = 0
        while got < total:
            rec = self.read_record(); items.append(('R', rec))
            got += rec.n if rec.kind in (13, 14) else 1
        return items

    def read_class_values(self, meta):
        vals = []; i = 0; n = len(meta['members'])
        pending_nulls = 0
        while i < n:
            bt = meta['btypes'][i]; ex = meta['extra'][i]
            if bt == B_PRIM: vals.append(('P', ex, self.r.prim(ex))); i += 1; continue
            rec = self.read_record(); vals.append(('R', rec))
            i += rec.n if rec.kind in (13, 14) else 1
        return vals

    def parse(self):
        while True:
            rec = self.read_record(); self.records.append(rec)
            if rec.kind == 11: break
        return self.records


class Emitter:
    def __init__(self): self.w = Writer()
    def mti(self, meta):
        w = self.w
        for bt in meta['btypes']: w.u8(bt)
        for bt, ex in zip(meta['btypes'], meta['extra']):
            if bt in (B_PRIM, B_PRIMARR): w.u8(ex)
            elif bt == B_SYSCLASS: w.lps(ex)
            elif bt == B_CLASS: w.lps(ex[0]); w.i32(ex[1])
    def vals(self, vals):
        for v in vals:
            if v[0] == 'P': self.w.prim(v[1], v[2])
            else: self.rec(v[1])
    def rec(self, rec):
        w = self.w; k = rec.kind; w.u8(k)
        if k == 0: [w.i32(x) for x in (rec.root, rec.header, rec.major, rec.minor)]
        elif k == 12: w.i32(rec.lib); w.lps(rec.name)
        elif k in (4, 5):
            m = rec.meta; w.i32(rec.oid); w.lps(m['name']); w.i32(len(m['members']))
            for s in m['members']: w.lps(s)
            self.mti(m)
            if k == 5: w.i32(m['lib'])
            self.vals(rec.values)
        elif k == 1: w.i32(rec.oid); w.i32(rec.mid); self.vals(rec.values)
        elif k == 6: w.i32(rec.oid); w.lps(rec.s)
        elif k == 9: w.i32(rec.ref)
        elif k in (10, 11): pass
        elif k == 13: w.u8(rec.n)
        elif k == 14: w.i32(rec.n)
        elif k == 8: w.u8(rec.t); w.prim(rec.t, rec.v)
        elif k == 15:
            w.i32(rec.oid); w.i32(rec.n); w.u8(rec.t)
            if rec.t == P_BYTE: w.out += rec.data
            else: [w.prim(rec.t, x) for x in rec.data]
        elif k in (16, 17): w.i32(rec.oid); w.i32(rec.n); self.vals(rec.items)
        elif k == 7:
            w.i32(rec.oid); w.u8(rec.atype); w.i32(rec.rank); [w.i32(x) for x in rec.lens]
            if rec.lbs is not None: [w.i32(x) for x in rec.lbs]
            w.u8(rec.bt)
            if rec.bt in (B_PRIM, B_PRIMARR): w.u8(rec.ex)
            elif rec.bt == B_SYSCLASS: w.lps(rec.ex)
            elif rec.bt == B_CLASS: w.lps(rec.ex[0]); w.i32(rec.ex[1])
            self.vals(rec.items)
        else: raise ValueError(k)


def parse(b): return Parser(b).parse()


def write(records):
    e = Emitter()
    for r in records: e.rec(r)
    return bytes(e.w.out)


def walk(records):
    """yield every Rec (depth-first), including nested inline records."""
    st = list(reversed(records))
    while st:
        r = st.pop(); yield r
        kids = getattr(r, 'values', None) or getattr(r, 'items', None) or []
        for v in reversed(kids):
            if v[0] == 'R': st.append(v[1])


if __name__ == '__main__':
    if sys.argv[1] == 'roundtrip':
        b = open(sys.argv[2], 'rb').read()
        recs = parse(b); out = write(recs)
        print('records', len(recs), 'in', len(b), 'out', len(out), 'identical', out == b)
