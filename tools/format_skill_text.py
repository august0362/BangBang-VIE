"""Readability pass over Vietnamese skill descriptions in m81331_locale_catalog.json.

Only the "text" side changes (the client matches on "source"). Idempotent: running twice is a no-op.
Run from the project root:  python tools/format_skill_text.py [--check]
"""
import json
import re
import sys
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / 'assets' / 'html5' / 'm81331_locale_catalog.json'
NL = '#ENTER#'
TOKEN = re.compile(r'(#COLOR_[^_#]*_|_END#|#ENTER#|#PH_[^#]*?_IC#|#EN_[^#]*?_ER#)')
TAG_TEXT = re.compile(r'#COLOR_[^_#]*_(.*?)_END#')
HEAD_DONE = '#COLOR_f108e3_'  # Marker colour of the rebuilt header line.
TYPE_COLOR = {'Kỹ năng': 'f108e3', 'Đánh thường': 'e88f1c'}
DMG_COLOR = {'Vật lý': 'ffae0d', 'Năng lượng': 'df84f3', 'Chuẩn': 'fff333'}
HEADING = '#COLOR_ffd24a_◆ {}_END#'


def plain(text):
    return re.sub(r'\s+', ' ', TAG_TEXT.sub(r'\1', text).replace('#ENTER#', ' ')).strip(' :<>')


def kind(text):
    t = plain(text).lower()
    if 'skill' in t or 'kỹ năng' in t:
        return 'Kỹ năng'
    if 'thường' in t:
        return 'Đánh thường'
    return None


def damage(text):
    t = plain(text).lower()
    found = []
    for words, label in ((('vật lý',), 'Vật lý'), (('năng lượng',), 'Năng lượng'), (('thực', 'chuẩn', 'thật'), 'Chuẩn')):
        if any(w in t for w in words):
            found.append(label)
    return found


HEADER = re.compile(r'^\s*Tính chất\s*:(?P<type>.*?)(?:\s{2,}|\s*(?=[:L]oại))\s*[:L]?oại (?:ST|sát thương)\s*:(?P<dmg>.*?)#ENTER#\s*'
                    r'(?:VP|Đạn) [bB]ay\s*:(?P<proj>.*?)(?=#ENTER#|$)', re.S)


def rebuild_header(text):
    m = HEADER.match(text)
    if not m:
        return text, False
    tags = []
    t = kind(m['type'])
    if t:
        tags.append(f'#COLOR_{TYPE_COLOR[t]}_{t}_END#')
    for d in damage(m['dmg']):
        tags.append(f'#COLOR_{DMG_COLOR[d]}_{d}_END#')
    if 'có' in plain(m['proj']).lower():
        tags.append('#COLOR_1bc38e_Đạn bay_END#')
    rest = text[m.end():]
    if not tags:
        return rest, False
    return ' · '.join(tags) + NL + rest, True


FILLER = re.compile(r'(?:Skill|Kỹ năng|Hiệu quả)(?: này)? (?:bao )?gồm (?:hiệu quả )?(?:chủ động và bị động|bị động và chủ động)\.?\s*', re.I)
HEAD_RE = re.compile(r'#COLOR_fff333_\s*(?:Hiệu quả )?(Bị [Đđ]ộng|Chủ [Đđ]ộng)\s*_END#\s*[:：]?\s*(?:#ENTER#)?', re.I)
RULE = re.compile(r'(?:#ENTER#\s*)?-{6,}\s*(?=#ENTER#|$)')


def heading(m):
    word = m.group(1).lower()
    return HEADING.format('NỘI TẠI' if word.startswith('bị') else 'KÍCH HOẠT') + NL


def words(segment, at_line_start):
    def skill(m):
        start = m.start() == 0 and at_line_start or re.search(r'(?:^|[.!?]\s|•\s)$', segment[:m.start()])
        return 'Kỹ năng' if start else 'kỹ năng'
    segment = re.sub(r'(?<![\wÀ-ỹ])[Ss]kill(?![\wÀ-ỹ])', skill, segment)
    segment = re.sub(r'(?<![\wÀ-ỹ])ST(?![\wÀ-ỹ])', 'sát thương', segment)
    segment = re.sub(r'(?<![\wÀ-ỹ])CD(?![\wÀ-ỹ])', 'hồi chiêu', segment)
    return segment


def split_lines(text):
    """Put each sentence of a multi-sentence paragraph on its own bullet line (outside colour runs)."""
    out_lines = []
    for line in text.split(NL):
        if not line.strip() or line.startswith('#COLOR_ffd24a_◆') or line.lstrip().startswith('•'):
            out_lines.append(line)
            continue
        pieces, depth, last, cuts = TOKEN.split(line), 0, 0, []
        flat = ''
        for piece in pieces:
            if piece.startswith('#COLOR_'):
                depth += 1
            elif piece == '_END#':
                depth = max(0, depth - 1)
            elif not TOKEN.fullmatch(piece) and depth == 0:
                for m in re.finditer(r'(?<=[.;!?])\s+(?=[A-ZÀ-Ỹ#(])|;\s*', piece):
                    cuts.append(len(flat) + m.end() if piece[m.start()] != ';' else (len(flat) + m.start(), len(flat) + m.end()))
            flat += piece
        if not cuts:
            out_lines.append(line)
            continue
        parts, prev = [], 0
        for cut in cuts:
            if isinstance(cut, tuple):
                parts.append(flat[prev:cut[0]])
                prev = cut[1]
            else:
                parts.append(flat[prev:cut].rstrip())
                prev = cut
        parts.append(flat[prev:])
        parts = [p.strip() for p in parts if p.strip(' .')]
        if len(parts) < 2:
            out_lines.append(line)
            continue
        out_lines.extend('• ' + (p[0].upper() + p[1:] if p[0].islower() else p) for p in parts)
    return NL.join(out_lines)


FORMATTED = re.compile(r'^(?:#COLOR_[0-9a-f]{6}_(?:Kỹ năng|Đánh thường|Vật lý|Năng lượng|Chuẩn|Đạn bay)_END#(?: · )?)+(?:#ENTER#|$)')


def tidy(text):
    if '◆' in text or FORMATTED.match(text):
        return text  # Already formatted.
    text, header = rebuild_header(text)
    text = FILLER.sub('', text)
    text = RULE.sub('', text)
    text = HEAD_RE.sub(heading, text)
    # Expand abbreviations outside control tokens.
    pieces = TOKEN.split(text)
    line_start = True
    for i, piece in enumerate(pieces):
        if TOKEN.fullmatch(piece):
            line_start = piece == NL or (line_start and piece.startswith('#COLOR_'))
            continue
        pieces[i] = words(piece, line_start)
        line_start = False
    text = ''.join(pieces)
    text = split_lines(text)
    return layout(text, header)


def layout(text, header):
    """Header, then sections: one blank line before each heading and before notes; bullets when 2+ lines."""
    lines = [line.strip() for line in text.split(NL)]
    head = lines.pop(0) if header and lines else None
    rows = []
    for line in lines:
        if not line:
            continue
        if line.startswith('#COLOR_ffd24a_◆'):
            rows.append(('heading', line))
        elif re.fullmatch(r'#COLOR_[^_#]*_.*_END#', line) and line.count('#COLOR_') == 1:
            rows.append(('note', line))
        else:
            rows.append(('text', line[1:].strip() if line.startswith('•') else line))
    bullets = sum(kind == 'text' for kind, _ in rows) > 1
    out, previous = [], None
    for kind, line in rows:
        if out and (kind == 'heading' or (kind == 'note' and previous != 'note')):
            out.append('')
        out.append('• ' + line if kind == 'text' and bullets else line)
        previous = kind
    if head is not None:
        out = [head, ''] + out if out else [head]
    return NL.join(out)


def main():
    check = '--check' in sys.argv
    data = json.loads(CATALOG.read_text(encoding='utf-8'))
    changed = 0
    targets = [(data['scoped']['battle']['skills'], 'szDesc'), (data['scoped']['menu']['skills'], 'description')]
    for table, field in targets:
        for entry in table.values():
            item = entry.get(field)
            if not item or not isinstance(item.get('text'), str):
                continue
            new = tidy(item['text'])
            if new != item['text']:
                changed += 1
                item['text'] = new
    print('changed', changed)
    if not check:
        CATALOG.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    main()
