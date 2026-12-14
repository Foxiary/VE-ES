"""
textstep.py - make the letters of a UI line step by their own width.

    python tools/textstep.py work/exefs-vi/main work/exefs-step/main
    python tools/textstep.py work/exefs-vi/main out/main --install
    python tools/textstep.py work/exefs-vi/main --check

WHAT IT FIXES
    The framed "route unlocked" banner of Virche Evermore printed
    "Đ ã   m ở   k h ó a   t u y ế n ..." - a wide gap around every accented
    letter, ASCII letters in a row of equal pitch, and a wide glyph such as `m`
    squeezed narrow. No font metric changes it. It is the same routine
    Collar x Malice VI met and documented in its CLAUDE.md ("Letter spacing on UI
    screens"): the engine's text-object drawer ("drawer 1") picks each
    character's pen step by a flag, and with the kerning flag clear it takes a
    FIXED CELL:

        multi-byte character -> the whole cell                 (size)
        single-byte character -> a fixed fraction of the cell   (size * 0.5)

    Japanese is all full-width and English all ASCII, so neither shipped build
    shows it. Vietnamese is both at once: an accented letter is a multi-byte
    character that draws as one ordinary glyph, so it steps twice as far as the
    ASCII letters beside it, and the glyph drawer centres a narrower glyph in
    its cell and squeezes a wider one into it.

    Measured off a screenshot of the banner (text left edges and centres, 1812
    px wide): ASCII glyph centres 27.5-28 px apart whatever the letter,
    multi-byte glyph centres 56 px, ratio 0.5 - which is exactly what
    `[font + 0xCFC]` holds when the font header's byte-0 flag is set.

WHERE IT IS IN THE USA v0 BUILD (.text offsets, build id a7e3b606...)
    0x10D620  builds the record of one character. `[x21+0x38]` is its pen step
              and the glyph drawer (0x10CFE0) draws a glyph of scale *
              atlas-width, atlas-width being the same byte as the advance
              (0x10A008 / 0x109760 both read `+0xA` of the atlas entry).
    0x10D794  `tbnz w8,#2` - the flag. Set: step = size * advance / divisor, the
              path the kerning screens already take. Clear: the fixed cell.
    0x10D9E0  the per-character line pass that decides where a line wraps and
              how wide it is; 0x10DA38 is the same flag test there.

WHAT IS CHANGED
    * 0x10D798..0x10D7C4  the flag-clear branch of the record builder now
      steps `size * advance / getSize()` for single- and multi-byte alike, the
      same formula the flag-set branch uses for a multi-byte character, so the
      step equals the glyph's own drawn width: no gap, no centring, no squeeze.
      (Re-uses the flag-set code through a branch to 0x10D7E0, which is
      `bl getSize` and falls into the common tail.)
    * 0x10DA38  `tbnz w10,#2` -> `b`: the wrap/line-width pass takes the
      proportional estimate instead of the fixed cell. Its ASCII divisor is
      byte 16 (the largest ASCII advance) rather than getSize(), which is the
      larger estimate, so a line is never judged narrower than it draws.

    The flag-SET path (the kerning screens) is NOT touched, so every screen that
    already looked right is bit-identical. This is deliberately narrower than
    Collar x Malice VI's patch, which sent every character down the proportional
    path and subtracted 12 font units because its 2021 font carries that much
    side bearing; this build's fonts are packed to the ink box (advance = ink
    + 2-3 units), so nothing is subtracted, and the glyph drawer needs no change
    because step and drawn width are now the same number.

SAFETY
    Every word is checked before it is written: the site must hold the stock
    word or this tool's own word (re-running is a no-op), anything else is
    refused, so a different build or an already hand-patched file is never
    half-edited. The result is re-read from the bytes that will ship: only the
    patched words differ in `.text`, `.rodata` and `.data` are identical, and
    all three SHA256 fields agree with the segments they cover.

    Only touch `exefs/main` with the game closed - it is read at start-up.
    Not verified in game yet: it is a static patch checked by disassembly.
"""
import argparse
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from exefs import nso_segments, SEGMENTS                  # noqa: E402
from applyexe import build, install, HASH_OFF, FLAG_COMPRESSED   # noqa: E402

BUILD_ID = 'a7e3b6060fc36cc5d75ea1132200b90937d46566'     # NSO header 0x40, 20 bytes
NOP = 0xD503201F


def b(at, to):
    """`b to` assembled at `at`."""
    return 0x14000000 | (((to - at) >> 2) & 0x3FFFFFF)


# (address in .text, stock word, new word, what it is)
PATCHES = [
    # --- record builder, flag-clear branch (stock: fixed cell) ---------------
    (0x10D798, 0xBD415680, 0xBD4042A0, 'ldr s0,[x20,#0x154] -> ldr s0,[x21,#0x40]  (advance)'),
    (0x10D79C, 0xBD003AA0, 0xAA1603E0, 'str s0,[x21,#0x38] -> mov x0,x22'),
    (0x10D7A0, 0x39400668, 0xBD415688, 'ldrb w8,[x19,#1] -> ldr s8,[x20,#0x154]  (size)'),
    (0x10D7A4, 0x350002C8, 0x5E21D809, 'cbnz w8 -> scvtf s9,s0'),
    (0x10D7A8, 0x5281A008, b(0x10D7A8, 0x10D7E0), 'mov w8,#0xd00 -> b 0x10D7E0 (bl getSize ...)'),
    (0x10D7AC, 0x72A00048, NOP, 'movk w8,#2,lsl#16'),
    (0x10D7B0, 0x9B0862E8, NOP, 'madd x8,x23,x8,x24'),
    (0x10D7B4, 0x52819F89, NOP, 'mov w9,#0xcfc'),
    (0x10D7B8, 0x72A00049, NOP, 'movk w9,#2,lsl#16'),
    (0x10D7BC, 0xBC696901, NOP, 'ldr s1,[x8,x9]  (the fixed ASCII fraction)'),
    (0x10D7C0, 0x1E210800, NOP, 'fmul s0,s0,s1'),
    (0x10D7C4, 0x1400000D, NOP, 'b 0x10D7F8'),
    # --- per-character line pass: take the proportional estimate -------------
    (0x10DA38, 0x371001EA, b(0x10DA38, 0x10DA74), 'tbnz w10,#2,0x10DA74 -> b 0x10DA74'),
]


def text_of(nso):
    """(file offset, size) of .text in an uncompressed NSO."""
    fo, mem, size = struct.unpack_from('<3I', nso, 0x10)
    if mem != 0:
        raise ValueError('.text is not mapped at 0 (%#x): addresses here would be off' % mem)
    return fo, size


def state(text):
    """'stock', 'patched' or a list of the sites that match neither."""
    kinds, bad = set(), []
    for addr, old, new, _why in PATCHES:
        cur = struct.unpack_from('<I', text, addr)[0]
        if cur == old:
            kinds.add('stock')
        elif cur == new:
            kinds.add('patched')
        else:
            bad.append((addr, cur, old))
    if bad:
        return bad
    return kinds.pop() if len(kinds) == 1 else 'mixed'


def apply(original):
    """(new NSO bytes, state it started in)."""
    if original[:4] != b'NSO0':
        raise ValueError('not an NSO')
    if original[0x40:0x54].hex() != BUILD_ID:
        raise ValueError('build id %s, expected %s - this is not the USA v0 main'
                         % (original[0x40:0x54].hex(), BUILD_ID))
    segs = dict(nso_segments(original))
    text = bytearray(segs['text'])
    start = state(text)
    if isinstance(start, list):
        raise ValueError('; '.join('%#x holds %08x, expected %08x' % s for s in start))
    if start == 'mixed':
        raise ValueError('some sites are patched and some are not - refusing to guess')
    for addr, _old, new, _why in PATCHES:
        struct.pack_into('<I', text, addr, new)
    segs['text'] = bytes(text)
    return build(original, segs), start


def verify(original, produced):
    """Re-read `produced`: None when it is exactly `original` plus the patches."""
    before = dict(nso_segments(original))
    after = dict(nso_segments(produced))
    if after['rodata'] != before['rodata'] or after['data'] != before['data']:
        return 'rodata/data khac ban goc'
    a, b_ = before['text'], after['text']
    if len(a) != len(b_):
        return '.text doi kich thuoc'
    sites = {addr: new for addr, _o, new, _w in PATCHES}
    for off in range(0, len(a), 4):
        want = sites.get(off, struct.unpack_from('<I', a, off)[0])
        if struct.unpack_from('<I', b_, off)[0] != want:
            return '.text khac o %#x' % off
    if struct.unpack_from('<I', produced, 0x0C)[0] & FLAG_COMPRESSED:
        return 'segment van dang nen'
    for i, (name, _hdr) in enumerate(SEGMENTS):
        if produced[HASH_OFF[i]:HASH_OFF[i] + 32] != hashlib.sha256(after[name]).digest():
            return 'hash %s khong khop' % name
    return None


def main():
    ap = argparse.ArgumentParser(description='letters step by their own width (Virche exefs/main)')
    ap.add_argument('nso', help='exefs/main - stock or the one applyexe.py wrote')
    ap.add_argument('out', nargs='?', help='where to write the patched main')
    ap.add_argument('--check', action='store_true', help='only say which state the file is in')
    ap.add_argument('--install', action='store_true',
                    help='also copy into the Ryujinx exefs mod folder (game closed)')
    ap.add_argument('--title-id', default='01009cf01bac4000')
    ap.add_argument('--mod-name', default='vn-translation')
    a = ap.parse_args()

    original = open(a.nso, 'rb').read()
    if a.check:
        text = dict(nso_segments(original))['text']
        print(state(text))
        return 0
    if not a.out:
        ap.error('out is required unless --check')
    produced, start = apply(original)
    bad = verify(original, produced)
    if bad:
        print('!! KIEM TRA HONG - %s' % bad)
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'wb') as fh:
        fh.write(produced)
    print('%s: %s -> %d word, %s byte -> %s' % (
        os.path.basename(a.nso), start, len(PATCHES), format(len(produced), ','), a.out))
    if a.install:
        print('da cai: %s' % install(a.out, a.title_id, a.mod_name))
    return 0


if __name__ == '__main__':
    sys.exit(main())
