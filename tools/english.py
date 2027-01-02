"""Build the English dictionary of the client from lang/en/*.json.

    python -B -X utf8 tools/english.py           # check and write assets/html5/m90_english_texts.json
    python -B -X utf8 tools/english.py --check   # only check

Each source file is a list of {"vi": text or [texts], "en": text}. Write normal sentences: the tool
finds the numbers itself, so "Gây 135% sát thương" also covers "Gây 150% sát thương". {a}, {b} stand
for anything the game fills in. Several "vi" texts may share one English text. "exact": true is for a
text whose number is not in the English ("Thứ 5" = "Thursday"). words.json holds the words to learn.
images.json: a picture with Vietnamese letters -> its English twin in art_src/english (run tools/art.py
first). The client reads the result in client/dist/entry/lang.js.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'lang' / 'en'
ART = ROOT / 'client' / 'dist' / 'bundles' / 'art_data.js'
TARGET = ROOT / 'assets' / 'html5' / 'm90_english_texts.json'
NUMBER = re.compile(r'\d+(?:[.,]\d+)*')
VIETNAMESE = re.compile('[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ\u4e00-\u9fff]', re.I)
NOUNS = ('second minute hour day week month time stack charge hit shot bullet target tank monster turn use round level '
         'point star slot page item shard card ticket pack chest coin kill death assist win player teammate vote unit '
         'mark clone arrow sword bolt bomb piece minion').split()
PLURAL = {**{noun: noun + 's' for noun in NOUNS}, 'match': 'matches', 'box': 'boxes', 'enemy': 'enemies', 'ally': 'allies'}
HEADS = {**PLURAL, 'wave': 'waves', 'skill': 'skills', 'turret': 'turrets'}  # "3 enemy tanks", not "3 enemies tanks"


def plain(text):
    """The same clean-up as plain() in lang.js."""
    text = re.sub(r'_END\.#(?=#)', '_END#.', unicodedata.normalize('NFC', text)).replace('#ENTER#', '\n')
    text = re.sub(r'#COLOR_[^_#]*_|_END#?|<[^>]*>', '', text)
    text = re.sub(r'#(?:PH|EN)_([^#]*?)_(?:IC|ER)#', r'\1', text)
    return re.sub(r' *\n *', '\n', re.sub(r'[ \t\u00a0]+', ' ', text)).strip()


def digits(number):
    return re.sub(r'[.,]', '', number).lstrip('0') or '0'


def value(number):
    """1,5 and 1.5 are one number, 15 is another; 1.000 and 1,000 are one thousand."""
    if re.fullmatch(r'[1-9]\d{0,2}(?:[.,]\d{3})+', number):
        return digits(number)
    return number.replace(',', '.')


def unit(text, end):
    """What a number counts, so that "5 seconds" never takes the place of "+5 HP"."""
    found = re.match(r'(%)|( ?(?:s\b|giây|seconds?\b))|( ?(?:x\b|lần|(?:more )?times?\b))', text[end:end + 12], re.I)
    return found.lastindex if found else 0


def template(vi, en):
    """(key, English with ¤0¤ … where each number of the Vietnamese text goes) or a problem text."""
    left, numbers = {}, list(NUMBER.finditer(vi))
    for index, number in enumerate(numbers):
        left.setdefault(digits(number[0]), []).append(index)
    used = set()

    def slot(match):
        places = left.get(digits(match[0]))
        if not places:
            return match[0]
        # the same value first, then a place that is still free, then the same unit, then the order of the text
        index = min(places, key=lambda i: (value(numbers[i][0]) != value(match[0]), i in used,
                                           unit(vi, numbers[i].end()) != unit(en, match.end()), i))
        used.add(index)
        return f'¤{index}¤'

    missing = [value for value in left if value not in {digits(n) for n in NUMBER.findall(en)}]
    if missing:
        return None, f'English lacks the number(s) {", ".join(missing)}'
    out = NUMBER.sub(slot, en)
    out = re.sub(r'(¤\d+¤ (?:' + '|'.join(PLURAL) + r') (?:repair |gun )?)(' + '|'.join(HEADS) + r')\b(?! enhancement)',
                 lambda m: m[1] + HEADS[m[2]], out)
    out = re.sub(r'(¤\d+¤ )(' + '|'.join(PLURAL) + r')\b(?! (?:' + '|'.join([*HEADS, *HEADS.values()]) + r'|repair|gun|enhancement)\b)',
                 lambda m: m[1] + PLURAL[m[2]], out)
    out = re.sub(r'\((¤\d+¤ (?:Day|Hour))\)', r'(\1s)', out)  # "(7 Days)", also when the row was written with 1
    return NUMBER.sub('¤', vi), out


def build():
    texts, patterns, problems = {}, {}, []
    for path in sorted(SOURCE.glob('*.json')):
        if path.name in ('words.json', 'images.json'):
            continue
        for row in json.loads(path.read_text(encoding='utf-8')):
            en = plain(row['en'])
            for vi in map(plain, [row['vi']] if isinstance(row['vi'], str) else row['vi']):
                where = f'{path.name}: {vi[:70]!r}'
                if VIETNAMESE.search(en):
                    problems.append(f'{where}: Vietnamese or Chinese letters in the English text')
                elif re.search(r'\{\w\}', vi):
                    if set(re.findall(r'\{\w\}', vi)) < set(re.findall(r'\{\w\}', en)):
                        problems.append(f'{where}: unknown placeholder')
                    patterns.setdefault(vi, en)
                elif row.get('exact'):
                    texts.setdefault(vi, en)
                else:
                    key, out = template(vi, en)
                    if key is None:
                        problems.append(f'{where}: {out}')
                    else:
                        texts.setdefault(key, out)
    words = json.loads((SOURCE / 'words.json').read_text(encoding='utf-8'))
    files = json.loads(re.search(r'files = (\{.*?\n\})', ART.read_text(encoding='utf-8'), re.S)[1].replace(',\n}', '\n}'))
    images = {}
    for source, logical in json.loads((SOURCE / 'images.json').read_text(encoding='utf-8')).items():
        if '\\' in source:
            problems.append(f'images.json: write {source} with /')
        elif logical not in files:
            problems.append(f'images.json: {logical} is not packed, run tools/art.py')
        elif not (ROOT / 'assets' / source.removeprefix('/')).is_file():
            problems.append(f'images.json: {source} does not exist')
        else:
            images[source] = '/html5/assets/custom/' + files[logical][0]
    return {'schemaVersion': 1, 'images': images, 'texts': dict(sorted(texts.items())), 'patterns': sorted(patterns.items()), 'words': words}, problems


def main():
    data, problems = build()
    for problem in problems:
        print('LỖI:', problem)
    print(f"{len(data['texts'])} câu, {len(data['patterns'])} mẫu câu, {len(data['images'])} ảnh, {len(data['words'])} từ để học")
    if problems:
        sys.exit(f'DỪNG: {len(problems)} lỗi, chưa ghi từ điển.')
    if '--check' in sys.argv:
        return
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if not TARGET.exists() or TARGET.read_bytes() != body:
        TARGET.write_bytes(body)
    print(f'TIẾNG ANH XONG: {TARGET.name}, {len(body) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
