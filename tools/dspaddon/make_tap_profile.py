#!/usr/bin/env python3
"""Add the optical -> Pi recording tap to a HiFiBerry DSP add-on profile + self-boot EEPROM image.

Register-only patch (no program change, checksum stays): a spare ASRC (ASRC2) takes the S/PDIF receiver and
runs at the SDATA_OUT3 clock; SDATA_OUT3 (wired to the Pi's I2S data-in, GPIO20) sends ASRC2 to the Pi.
ASRC7 keeps feeding the DSP core exactly as before. Register meanings from HiFiBerry's spdif2pi script
(hifiberry-os, dsptoolkit/spdif2pi), which does the same with ASRC6 - on the DSP add-on ASRC6 drives the
amplifier outputs, so this uses the unused ASRC2.

  reg     name               v15/DP192  tap
  0xF102  ASRC_INPUT2        0x0000     0x0003  (S/PDIF receiver)
  0xF142  ASRC_OUT_RATE2     0x0000     0x0004  (SDATA_OUT3 rate)
  0xF194  SOUT_SOURCE20      0x003B     0x0013  (ASRC2 -> SDATA_OUT3 ch 0/1)   [was ASRC7]
  0xF195  SOUT_SOURCE21      0x003B     0x0000  (SDATA_OUT3 ch 2/3 off)         [was ASRC7]
  0xF21C  SERIAL_BYTE_7_0    0x0040     0x6C40  (SDATA_OUT3 clock slave on the Pi I2S clocks)

usage: make_tap_profile.py <profile.xml> <eeprom.bin> <out.xml> <out.bin> [--revert]
"""
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import selfboot as sb  # noqa: E402

TAP = {0xF102: (0x0000, 0x0003, 'ASRC_INPUT2'),
       0xF142: (0x0000, 0x0004, 'ASRC_OUT_RATE2'),
       0xF194: (0x003B, 0x0013, 'SOUT_SOURCE20'),
       0xF195: (0x003B, 0x0000, 'SOUT_SOURCE21'),
       0xF21C: (0x0040, 0x6C40, 'SERIAL_BYTE_7_0')}
INSERT_AFTER = {'ASRC_INPUT2': 'ASRC_INPUT1', 'ASRC_OUT_RATE2': 'ASRC_OUT_RATE1'}
NAME_SUFFIX = ' + S/PDIF capture'


def image_from_xml(x):
    mem, page = {}, None
    for m in re.finditer(r'ParamName="([^"]+)"[^>]*>([^<]*)</action>', x):
        if m.group(1) == 'g_PageAddress':
            page = int.from_bytes(bytes.fromhex(m.group(2)), 'big')
        elif m.group(1).startswith('Page_'):
            for i, b in enumerate(bytes.fromhex(m.group(2))):
                mem[page + i] = b
    return mem


def patch_image(img, revert):
    p = sb.parse(img)
    done = set()
    for b in p['blocks']:
        if b['mem'] != 0 or b['base'] < 0xF000:
            continue
        d = bytearray(b['data'])
        for reg, (old, new, name) in TAP.items():
            i = reg - b['base']
            if 0 <= i < len(d) // 4:
                cur = int.from_bytes(d[4 * i:4 * i + 4], 'big')
                want_from, want_to = (new, old) if revert else (old, new)
                assert cur == want_from, f'{name} {reg:#x}: image has {cur:#x}, expected {want_from:#x}'
                d[4 * i:4 * i + 4] = want_to.to_bytes(4, 'big')
                done.add(reg)
        b['data'] = bytes(d)
    assert done == set(TAP), f'registers not in any image block: {[hex(r) for r in set(TAP) - done]}'
    out = sb.build(p['header'], p['blocks'], p['size'])
    assert sb.checksum_ok(out) and len(out) == len(img)
    return out


def patch_xml(x, new_img, revert):
    # 1) EEPROM pages (Page_* payloads) from the new image, same page layout
    mem, page, parts, pos = None, None, [], 0
    for m in re.finditer(r'(ParamName="([^"]+)"[^>]*>)([^<]*)(</action>)', x):
        name = m.group(2)
        if name == 'g_PageAddress':
            page = int.from_bytes(bytes.fromhex(m.group(3)), 'big')
        elif name.startswith('Page_'):
            n = len(bytes.fromhex(m.group(3)))
            newhex = ' '.join(f'{b:02X}' for b in new_img[page:page + n].ljust(n, b'\0'))
            parts.append(x[pos:m.start(3)] + newhex)
            pos = m.end(3)
    x = ''.join(parts) + x[pos:]
    # 2) register writes of the running-program download (last occurrence of each register)
    def line_re(name):
        return re.compile(r'(\s*<action instr="writeXbytes" len="4" addr="(\d+)" AddrIncr="0" ParamName="IC 1\.'
                          + re.escape(name) + r'" DspName="IC 1">)([0-9A-F ]+)(</action>)')
    for reg, (old, new, name) in TAP.items():
        frm, to = (new, old) if revert else (old, new)
        hits = list(line_re(name).finditer(x))
        val = f'{to >> 8:02X} {to & 0xFF:02X}'
        if hits:
            h = hits[-1]
            assert int(h.group(3).replace(' ', ''), 16) == frm, f'{name}: XML has {h.group(3)}, expected {frm:#06x}'
            x = x[:h.start(3)] + val + x[h.end(3):]
        else:
            assert not revert and name in INSERT_AFTER, f'{name}: no write in the XML'
            anchor = list(line_re(INSERT_AFTER[name]).finditer(x))[-1]
            indent = re.match(r'\s*', anchor.group(0)).group(0)
            x = (x[:anchor.end()] + f'{indent}<action instr="writeXbytes" len="4" addr="{reg}" AddrIncr="0" '
                 f'ParamName="IC 1.{name}" DspName="IC 1">{val}</action>' + x[anchor.end():])
    # drop lines this script inserted when reverting (value 00 00 = power-on default)
    if revert:
        for name in INSERT_AFTER:
            x = re.sub(r'\n\s*<action [^>]*ParamName="IC 1\.' + name + r'"[^>]*>00 00</action>', '', x)
    note = '<!-- optical->Pi tap: ASRC2=S/PDIF @SDATA_OUT3, SOUT20=ASRC2, SERIAL_BYTE_7_0=0x6C40 (make_tap_profile.py) -->'
    if revert:
        x = x.replace(f'                {note}\n', '')
    elif note not in x:
        x = x.replace('<beometa>\n', f'<beometa>\n                {note}\n', 1)
    # the capture profile has the same program checksum as its source, so it gets its own name in the web UI
    def rename(m):
        name = m.group(2)
        if revert:
            name = name[:-len(NAME_SUFFIX)] if name.endswith(NAME_SUFFIX) else name
        elif not name.endswith(NAME_SUFFIX):
            name += NAME_SUFFIX
        return m.group(1) + name + m.group(3)
    x = re.sub(r'(<metadata type="profileName">)([^<]*)(</metadata>)', rename, x, count=1)
    return x


def prog_md5(x):
    return hashlib.md5(sb.xml_real_download(x)[0]).hexdigest().upper()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    revert = '--revert' in sys.argv
    xml_in, bin_in, xml_out, bin_out = args
    x = open(xml_in, encoding='utf-8').read()
    img = open(bin_in, 'rb').read()
    mem = image_from_xml(x)
    assert bytes(mem.get(i, 0) for i in range(len(img))) == img, 'EEPROM image differs from the XML Page_ data'
    new_img = patch_image(img, revert)
    nx = patch_xml(x, new_img, revert)
    mem2 = image_from_xml(nx)
    assert bytes(mem2.get(i, 0) for i in range(len(new_img))) == new_img, 'XML pages do not match the new image'
    assert prog_md5(nx) == prog_md5(x), 'program changed'
    open(xml_out, 'w', encoding='utf-8', newline='').write(nx)
    open(bin_out, 'wb').write(new_img)
    print(f'program checksum {prog_md5(nx)} (unchanged)')
    print(f'{xml_out}: sha256 {hashlib.sha256(nx.encode()).hexdigest()}')
    print(f'{bin_out}: {len(new_img)} bytes, sha256 {hashlib.sha256(new_img).hexdigest()}')
    for reg, (old, new, name) in TAP.items():
        print(f'  {reg:#06x} {name:16s} {old:#06x} -> {new:#06x}' if not revert else f'  {reg:#06x} {name:16s} {new:#06x} -> {old:#06x}')


if __name__ == '__main__':
    main()
