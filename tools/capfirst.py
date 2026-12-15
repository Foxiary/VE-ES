"""
capfirst.py - capitalise the first letter of a dialogue box where the English does.

    python capfirst.py work/virche_vi.xlsx work/virche_vi_cap.xlsx --story STORY.cpk
    python capfirst.py in.xlsx out.xlsx --story STORY.cpk --font dist/SYSTEM.cpk \
                       --report work/viet_hoa_khung_thoai.xlsx

WHY
    The Vietnamese was translated line by line against the Japanese build, and a
    sentence often runs on from one message box into the next with a small
    letter. The translators want a new dialogue box to open the way the English
    one does (asked and answered on 2026-12-14, after two narrower rules based on
    punctuation alone were wrong: 101.DAT 6181 "vấn đề tuổi thọ..." is a new box
    after "...tại đó..." and the English opens it on "Altering").

    Measured on the main game (bang dich 14/12): 37,747 boxes in the message
    window, 531 open on a small letter. The English line of 530 of them opens on
    a capital - the English localisation capitalises nearly every box - and one
    on a small letter. None has an empty English line.

WHICH BOXES
    Only the message window (`textwidth.WINDOW_DIALOGUE`). The framed monologue
    screen and the two narrow windows lay narration over the picture, several
    boxes to a screen, so the start of a box there is not the start of anything
    the reader sees.

    A box is every text slot of the run, including the ones English left empty.
    Translators write into those: in 302.DAT the line "...Dù là bất cứ phép màu
    nào," sits in a slot that holds only a spacer in English and Japanese, and
    the next line "tôi cũng sẽ bám lấy bằng mọi giá." is the second line of the
    same box, not the first. Leaving those slots out (`keep_blank=False`) made the
    first version of this tool capitalise 27 lines in the middle of a box.

VAR BOXES
    A `var` instruction is a message box of its own that ships several versions
    of the same lines (highlighted or not, default name or #NAME[1]). Each
    version is drawn as the box, so the first line of every version is a box
    start: the rows whose English, tags removed, is the English of the first
    row. In 101.DAT 4681 and 103.DAT 5108 the plain version already opened on a
    capital and the highlighted one did not.

THE RULE
    The first letter of a dialogue box is capitalised when it is a small letter
    and the English line of the same row
      - opens on a capital (opening quotes, brackets, "..." and dashes skipped)
      - or has no letter to go by (empty, a number, #NAME[n]) and the line
        before the box, by id, ends in . ! ? or an ellipsis ("—." after a dash
        does not count: a stray full stop on a sentence still running)
    The Vietnamese first letter is found skipping colour tags, opening quotes,
    brackets and spaces. A box that opens on #NAME[n] opens on the player's name,
    and one that opens on "..." is a trailing-off or a stutter: neither is ever
    touched. Only that one letter changes, so the byte length stays the same.

THE WIDTH GUARD
    A capital is wider than its small letter. A line that fits the box before
    and would not after is left as it was and listed in the report as skipped.

HAND EDITS (--fixes)
    Capitalising a box that continued the sentence of the box before leaves that
    box ending on a comma or on nothing. Those were re-punctuated, and where
    needed both boxes re-translated, by hand (2026-12-14, 462 box pairs); the
    edits live in a workbook and are applied before the capitals, each only while
    its line still reads as it did when it was written. The same edits were then
    written into the translators' own sheet, so a sheet downloaded after that day
    already holds them and they count as "da co san" rather than stale.

Rows are only rewritten in the output workbook; the input is not touched.
"""
import argparse
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cpk import CPK                                         # noqa: E402
from stcm2l import Script                                   # noqa: E402
from mksheet import detect_delta, STORY_ROLES               # noqa: E402
from textwidth import (Widths, CEILING, ceiling_for, UNMEASURED,   # noqa: E402
                       WINDOW_DIALOGUE, WINDOW_OPS)
from linebreak import to_game                               # noqa: E402
from reflow import boxes_with_window, resolve_font          # noqa: E402

MARKUP = re.compile(r'#Color\[\d+\]|#NAME\[\d+\]|#n|#Ruby\[[^\]]*\]')
# Tags that draw nothing. #NAME[n] is left out on purpose: it prints the
# player's name, so a box that opens on it opens on a name, not on a letter.
INVISIBLE = re.compile(r'#Color\[\d+\]|#n|#Ruby\[[^\]]*\]')
OPENERS = set('"“”\'‘’「」『』（([［〈《 　\t')
CLOSERS = set(' 　"”’\'」』）)］]')
DASHES = '—–-~'


def plain(text):
    return MARKUP.sub('', text or '')


def sentence_finished(text):
    """True when `text` ends on sentence punctuation, ellipsis included (see THE RULE)."""
    t = plain(text).rstrip()
    while t and t[-1] in CLOSERS:
        t = t[:-1]
    m = re.search(r'[.!?…]+$', t)
    if not m:
        return False
    before = t[:m.start()].rstrip()
    return not (before and before[-1] in DASHES)


def first_letter_at(cell):
    """Index of the first lower-case letter that opens `cell`, else None."""
    i = 0
    while i < len(cell):
        m = INVISIBLE.match(cell, i)
        if m:
            i = m.end()
            continue
        if cell[i] in OPENERS:
            i += 1
            continue
        c = cell[i]
        if c.isalpha() and c.islower() and len(c.upper()) == 1 and c.upper() != c:
            return i
        return None
    return None


def capitalised(cell):
    """`cell` with its first letter in capitals, or None if it does not open on a lower-case letter."""
    i = first_letter_at(cell)
    return None if i is None else cell[:i] + cell[i].upper() + cell[i + 1:]


def boxes_in_order(script, delta, sheet, cells):
    """[(kind, [row id, ...], window)] - every box the reader sees, in script order.

    `text` boxes come from reflow.boxes_with_window(); keep_blank, because a slot
    English left empty is still a line of the box once the sheet puts Vietnamese
    in it (see WHICH BOXES). `var` boxes are single instructions whose rows are
    the blocks the sheet names for it, in file order.
    """
    out = []
    for rows, window in boxes_with_window(script, delta, sheet, keep_blank=True):
        out.append((int(rows[0].split('___')[0]), 'text', rows, window))
    var_rows = collections.defaultdict(list)
    for rid in cells:
        if rid.endswith('_var'):
            var_rows[int(rid.split('___')[0])].append(rid)
    roles = {op + delta: role for op, role in STORY_ROLES.items()}
    windows = {op + delta: op for op in WINDOW_OPS}
    window = 0
    for k, ins in enumerate(script.instructions):
        # The window is a mode switch that sticks, as in boxes_with_window().
        if ins.global_call == 1 and ins.opcode in windows:
            window = windows[ins.opcode]
        if roles.get(ins.opcode) == 'var' and k in var_rows:
            rows = sorted(var_rows[k], key=lambda rid: int(rid.split('___')[1].split('_')[0], 16))
            out.append((k, 'var', rows, window))
    out.sort(key=lambda box: box[0])
    return [(kind, rows, window) for _k, kind, rows, window in out]


def english_capital(en):
    """True when the English line opens on a capital, False on a small letter,
    None when it has no letter to go by (empty, a number, the player's name)."""
    i = 0
    while i < len(en or ''):
        m = INVISIBLE.match(en, i)
        if m:
            i = m.end()
            continue
        if en.startswith('#NAME[', i):
            return None
        if en[i] in OPENERS or en[i] in '.…' or en[i] in DASHES:
            i += 1
            continue
        return en[i].isupper() if en[i].isalpha() else None
    return None


def version_starts(rows, en):
    """The rows of a var box that each open one version of it (see VAR BOXES)."""
    first = plain(en.get(rows[0], '')).strip()
    return [rid for rid in rows if plain(en.get(rid, '')).strip() == first] or rows[:1]


def find_changes(cu, wb, widths, ceiling):
    """Walk every script's boxes in order. -> (changes, stats).

    changes: {(sheet, row id): dict(prev, en, old, new, basis, skipped)}
    """
    stats = collections.Counter()
    changes = {}
    for _i, name, row in cu.files():
        if not name.endswith('.DAT'):
            continue
        sheet = os.path.splitext(os.path.basename(name))[0]
        if sheet not in wb.sheetnames:
            continue
        script = Script(cu.read(row))
        delta = detect_delta(script)
        if delta is None:
            continue
        cells, en = {}, {}
        for r in wb[sheet].iter_rows(min_row=2, values_only=True):
            if r and r[0] and len(r) > 2:
                rid = str(r[0]).strip()
                en[rid] = str(r[1] or '')
                if r[2]:
                    cells[rid] = str(r[2])
        prev_last = None
        for kind, rows, window in boxes_in_order(script, delta, sheet, cells):
            real = [rid for rid in rows if plain(cells.get(rid, '')).strip(' 　')]
            if not real:
                continue
            stats['boxes'] += 1
            starts = real[:1] if kind == 'text' else version_starts(real, en)
            for rid in starts if window == WINDOW_DIALOGUE else ():
                old = cells[rid]
                new = capitalised(old)
                if new is None:
                    continue
                stats['start lower-case'] += 1
                cap = english_capital(en.get(rid, ''))
                if cap is None:
                    basis = 'dau cau'
                    cap = prev_last is not None and sentence_finished(prev_last)
                else:
                    basis = 'ban Anh'
                if not cap:
                    stats['kept: ' + basis] += 1
                    continue
                skipped = ''
                limit = ceiling_for(window, ceiling)
                # over() is negative while there is room to spare, so only a
                # positive result is a line past the box.
                now = widths.over(to_game(new.strip()), limit)
                if now > 0 and now > widths.over(to_game(old.strip()), limit):
                    skipped = 'would overflow the box'
                stats['skipped: ' + skipped if skipped else 'capitalised: ' + basis] += 1
                changes[(sheet, rid)] = dict(prev=prev_last or '', en=en.get(rid, ''), old=old,
                                             new=new, basis=basis, skipped=skipped)
            prev_last = cells[real[-1]]
    return changes, stats


def write_report(path, changes):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'viet hoa dau khung'
    ws.append(['Tab', 'Mã dòng', 'Câu liền trước (đoạn cuối)', 'Bản Anh', 'Trước khi sửa',
               'Sau khi sửa', 'Căn cứ', 'Ghi chú'])
    basis = {'ban Anh': 'bản Anh viết hoa', 'dau cau': 'bản Anh trống - theo dấu câu'}
    for (sheet, rid), c in sorted(
            changes.items(), key=lambda kv: (kv[0][0], int(kv[0][1].split('___')[0]))):
        ws.append([sheet, rid, plain(c['prev']).strip()[-70:], c['en'], c['old'],
                   c['old'] if c['skipped'] else c['new'], basis[c['basis']],
                   'Chưa sửa: viết hoa làm dòng này tràn khung' if c['skipped'] else ''])
    for col, w in zip('ABCDEFGH', (7, 22, 48, 48, 48, 48, 24, 40)):
        ws.column_dimensions[col].width = w
    wb.save(path)


FIX_COLUMNS = ('Tab', 'Mã dòng', 'Trước khi sửa', 'Sau khi sửa')


def apply_fixes(wb, path):
    """Apply the hand edits in `path` to `wb` in place. -> Counter of outcomes.

    `path` is a workbook with (at least) the columns of FIX_COLUMNS, found by
    their header. A row is applied only while the line still reads "Trước khi
    sửa": once the translators change that line in their sheet, the edit is
    stale and skipped - and listed - rather than overwriting their new text.
    """
    import openpyxl
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = [str(h or '').strip() for h in next(rows)]
    col = {name: header.index(name) for name in FIX_COLUMNS}
    fixes = {}
    for r in rows:
        if r and r[col['Tab']] and r[col['Mã dòng']]:
            fixes[(str(r[col['Tab']]).strip(), str(r[col['Mã dòng']]).strip())] = (
                str(r[col['Trước khi sửa']] or ''), str(r[col['Sau khi sửa']] or ''))
    out = collections.Counter()
    seen = set()
    for sheet in wb.sheetnames:
        if not sheet.isdigit():
            continue
        for r in wb[sheet].iter_rows(min_row=2):
            key = (sheet, str(r[0].value).strip() if r[0].value else '')
            if key not in fixes:
                continue
            seen.add(key)
            old, new = fixes[key]
            now = str(r[2].value or '').strip()
            if now == old.strip():
                r[2].value = new
                out['sua tay - da ap'] += 1
            elif now in (new.strip(), (capitalised(new) or new).strip()):
                # The translators' sheet carries the edit already, as the box rule
                # may have capitalised it: it was written back to their Google
                # Sheet on 2026-12-14, so a fresh download has it. Checked after
                # the old text, because a few edits only lower-case a first letter.
                out['sua tay - bang dich da co san'] += 1
            else:
                out['sua tay - bo qua, dong da doi'] += 1
                print('   bo qua %s %s: bang dich da doi thanh %r' % (key[0], key[1], r[2].value))
    for key in sorted(set(fixes) - seen):
        out['sua tay - khong thay dong'] += 1
        print('   khong thay %s %s' % key)
    return out


def main():
    ap = argparse.ArgumentParser(
        description='capitalise the first letter of dialogue boxes where the English does')
    ap.add_argument('src', help='workbook from mksheet.py --merge (and filltitles.py)')
    ap.add_argument('out', help='workbook to write; src is left untouched')
    ap.add_argument('--story', default='STORY.cpk',
                    help='the stock STORY.cpk whose boxes the rows belong to')
    ap.add_argument('--font', default=None,
                    help='SYSTEM.cpk whose fonts the build ships; defaults to dist/SYSTEM.cpk')
    ap.add_argument('--ceiling', type=int, default=CEILING)
    ap.add_argument('--report', help='write every changed row to this workbook (Vietnamese, for the translators)')
    ap.add_argument('--fixes', help='workbook of hand edits applied before capitalising (see apply_fixes)')
    a = ap.parse_args()

    import openpyxl
    font, is_stock = resolve_font(a.font)
    if is_stock:
        sys.exit('!! ' + UNMEASURED)
    if a.ceiling is None:
        sys.exit('!! ' + UNMEASURED)
    print('font do: %s' % font)
    widths = Widths.from_cpk(font)

    wb = openpyxl.load_workbook(a.src)
    fixed = apply_fixes(wb, a.fixes) if a.fixes else collections.Counter()
    changes, stats = find_changes(CPK(a.story), wb, widths, a.ceiling)
    stats.update(fixed)

    for sheet in wb.sheetnames:
        if not sheet.isdigit():
            continue
        for r in wb[sheet].iter_rows(min_row=2):
            key = (sheet, str(r[0].value).strip() if r[0].value else '')
            hit = changes.get(key)
            if hit and not hit['skipped']:
                r[2].value = hit['new']
    wb.save(a.out)
    if a.report:
        write_report(a.report, changes)

    for k, v in stats.most_common():
        print('%-34s %6d' % (k, v))
    print('-> %s' % a.out)


if __name__ == '__main__':
    main()
