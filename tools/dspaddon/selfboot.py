"""ADAU145x self-boot EEPROM images as SigmaStudio writes them for the HiFiBerry DSP add-on.

Layout (checked against HiFiBerry's v15 image, see hifiberrydsp/parser/xmlprofile.py):
  16-byte header: 0xAA, first block address (3 bytes BE), 12 bytes boot settings
  blocks: 8-byte header [flags (0x80 = last), memtype (0 DM0, 1 DM1, 2 PM), base addr u16 BE,
          length in words u16 BE, 2 x 0x00] + length*4 data bytes.  Registers (base >= 0xF000) use
          memtype 0 with one 16-bit register per 32-bit word.
  footer: 8-byte BE sum of all preceding 32-bit BE words, then 0x00 padding to the image size.
"""
import re


def parse(img):
    hdr = img[:16]
    addr = int.from_bytes(img[1:4], 'big')
    blocks = []
    while True:
        h = img[addr:addr + 8]; n = int.from_bytes(h[4:6], 'big')
        blocks.append({'flags': h[0], 'mem': h[1], 'base': int.from_bytes(h[2:4], 'big'),
                       'h67': h[6:8], 'data': img[addr + 8:addr + 8 + 4 * n]})
        addr += 8 + 4 * n
        if h[0] & 0x80: break
    csum = int.from_bytes(img[addr:addr + 8], 'big')
    return {'header': hdr, 'first': int.from_bytes(img[1:4], 'big'), 'blocks': blocks,
            'checksum': csum, 'end': addr + 8, 'size': len(img)}


def build(header, blocks, size):
    out = bytearray(header)
    for i, b in enumerate(blocks):
        assert len(b['data']) % 4 == 0
        flags = 0x80 if i == len(blocks) - 1 else 0x00
        out += bytes([flags, b['mem']]) + b['base'].to_bytes(2, 'big') + (len(b['data']) // 4).to_bytes(2, 'big') + b.get('h67', b'\0\0')
        out += b['data']
    s = sum(int.from_bytes(out[i:i + 4], 'big') for i in range(0, len(out), 4))
    out += (s & 0xFFFFFFFFFFFFFFFF).to_bytes(8, 'big')
    assert len(out) <= size, f'image {len(out)} bytes exceeds {size}'
    return bytes(out) + b'\0' * (size - len(out))


def checksum_ok(img):
    p = parse(img)
    s = sum(int.from_bytes(img[i:i + 4], 'big') for i in range(0, p['end'] - 8, 4))
    return (s & 0xFFFFFFFFFFFFFFFF) == p['checksum']


def xml_real_download(xml_text):
    """Program Data / DM0 Data / DM1 Data payloads of the *running-program* download (the last ones in the XML)."""
    acts = list(re.finditer(r'<action instr="writeXbytes" len="(\d+)" addr="(\d+)"[^>]*ParamName="([^"]+)"[^>]*>([^<]*)</action>', xml_text))
    last = {}
    for a in acts:
        if a.group(3) in ('Program Data', 'DM0 Data', 'DM1 Data'): last[a.group(3)] = bytes.fromhex(a.group(4))
    return last['Program Data'], last['DM0 Data'], last['DM1 Data']


def compose(program, dm0, dm1, dm0_ranges, dm1_ranges, reg_blocks, header, size):
    """dm*_ranges: list of (first_word, last_word) inclusive. reg_blocks: register blocks (dicts) copied from a reference."""
    blocks = []
    for a, b in dm0_ranges: blocks.append({'mem': 0, 'base': a, 'data': dm0[4 * a:4 * (b + 1)]})
    for a, b in dm1_ranges: blocks.append({'mem': 1, 'base': a, 'data': dm1[4 * a:4 * (b + 1)]})
    blocks.append({'mem': 2, 'base': 0, 'data': program})
    blocks += [dict(r) for r in reg_blocks]
    return build(header, blocks, size)


def ranges_from_params(param_addrs, dm0_words, dm1_words, gap=64, dm0_floor=16):
    """SigmaStudio's choice reproduced for v15: DM0 blocks = parameter address clusters, the first one starting at
    word 16 (framework data); DM1 block = word 0 .. last DM1 parameter.  Verified by rebuilding v15 byte-for-byte."""
    d0 = sorted(a for a in param_addrs if a < 0x6000)
    d1 = sorted(a - 0x6000 for a in param_addrs if 0x6000 <= a < 0xC000)
    cl = [[d0[0], d0[0]]]
    for v in d0[1:]:
        if v - cl[-1][1] <= gap: cl[-1][1] = v
        else: cl.append([v, v])
    cl[0][0] = min(cl[0][0], dm0_floor)
    dm0_ranges = [tuple(c) for c in cl]
    dm1_ranges = [(0, max(d1))] if d1 else []
    # every non-zero word must be covered
    def covered(words, rs):
        bad = [i for i in range(len(words) // 4) if int.from_bytes(words[4 * i:4 * i + 4], 'big') and not any(a <= i <= b for a, b in rs)]
        return bad
    assert not covered(dm0_words, dm0_ranges), ('DM0 non-zero outside blocks', covered(dm0_words, dm0_ranges)[:10])
    assert not covered(dm1_words, dm1_ranges), ('DM1 non-zero outside blocks', covered(dm1_words, dm1_ranges)[:10])
    return dm0_ranges, dm1_ranges
