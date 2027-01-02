"""Build graphify-out/system_map.html (interactive, Vietnamese and English) and two Markdown files for other AIs.

content.json holds the explanations. Code sizes and call counts are measured from the project and the Graphify graph.
"""
import collections
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent
OUT = ROOT / 'graphify-out'
TEXT = {'.py', '.js', '.mjs', '.css', '.html', '.json', '.cpp', '.conf', '.inc', '.service', ''}


def owner_of(modules):
    """path -> module id; the longest matching prefix wins."""
    prefixes = sorted(((p, m['id']) for m in modules for p in m['match']), key=lambda x: -len(x[0]))
    return lambda path: next((ident for prefix, ident in prefixes if path.startswith(prefix)), None)


def measure(modules):
    owner = owner_of(modules)
    stats = {m['id']: {'files': 0, 'lines': 0, 'symbols': 0, 'sizes': {}} for m in modules}
    named = {f[0] for m in modules for f in m['files']}
    missing = [path for path in sorted(named) if not (ROOT / path).is_file()]
    if missing:
        sys.exit('DỪNG: content.json nhắc tới file không còn: ' + ', '.join(missing))
    listed = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard'], cwd=ROOT, capture_output=True,
                            text=True, encoding='utf8', check=True).stdout.splitlines()
    for path in listed:
        ident, file = owner(path), ROOT / path
        if ident is None or not file.is_file():
            continue
        stats[ident]['files'] += 1
        if file.suffix in TEXT:
            lines = file.read_bytes().count(b'\n') + 1
            stats[ident]['lines'] += lines
            if path in named:
                stats[ident]['sizes'][path] = lines
    for m in modules:  # a file may be shown by a module other than its owner
        for path, *_ in m['files']:
            stats[m['id']]['sizes'].setdefault(path, (ROOT / path).read_bytes().count(b'\n') + 1)
    graph = json.loads((OUT / 'graph.json').read_text('utf8'))
    home = {n['id']: owner(n.get('source_file') or '') for n in graph['nodes']}
    for ident in home.values():
        if ident:
            stats[ident]['symbols'] += 1
    calls = collections.Counter()
    for link in graph['links']:
        a, b = home.get(link['source']), home.get(link['target'])
        if a and b and a != b:
            calls[a, b] += 1
    return stats, [[a, b, n] for (a, b), n in calls.most_common() if n >= 5]


def document(data, lang):
    """The whole map as one Markdown file that any AI can read."""
    vi = lang == 0
    say = lambda a, b: a if vi else b  # noqa: E731
    text = lambda value: value if isinstance(value, str) else value[lang]  # noqa: E731
    names = {m['id']: m['name'][lang] for m in data['modules']}
    out = [f"# {data['title'][lang]}", '', data['intro'][lang], '',
           say('Tài liệu này dành cho AI và người học kỹ thuật phần mềm. Số dòng và số lần gọi được đo từ code thật. '
               'Khi trả lời, hãy dựa vào nội dung dưới đây và nói rõ chỗ nào là suy đoán.',
               'This document is for AIs and people learning software engineering. Line and call counts are measured from '
               'the real code. When answering, rely on the text below and say clearly what is a guess.'), '',
           '## ' + say('Sơ đồ', 'Diagram'), '', '```mermaid', 'flowchart LR']
    for zone, title in data['zones'].items():
        out += [f'  subgraph {zone}["{title[lang]}"]',
                *(f'    {m["id"]}["{names[m["id"]]}"]' for m in data['modules'] if m['zone'] == zone), '  end']
    seen = dict.fromkeys((a, b) for f in data['flows'] for a, b, *_ in f['steps'] if a != b)
    out += [f'  {a} --> {b}' for a, b in seen] + ['```', '']
    for m in data['modules']:
        s = data['stats'][m['id']]
        out += [f"## Module: {names[m['id']]} {{#{m['id']}}}", '',
                f"{text(data['zones'][m['zone']])}. {text(m['tag'])}. " +
                say(f"{s['files']} file, {s['lines']} dòng.", f"{s['files']} files, {s['lines']} lines."), '',
                text(m['what']), '',
                f"- {say('Nhận', 'Takes')}: {text(m['in'])}", f"- {say('Trả', 'Gives')}: {text(m['out'])}",
                f"- {say('Vì sao làm vậy', 'Why it is built this way')}: {text(m['why'])}"]
        out += [f"- {say('Khái niệm', 'Idea')}: {e[lang]}{f' ({e[1]})' if vi else ''}. {e[2 + lang]}" for e in m['se']]
        out += [f"- File `{f[0]}`: {f[1 + lang]}" for f in m['files']]
        used = [f'{names[b]} ({n})' for a, b, n in data['calls'] if a == m['id']][:6]
        if used:
            out.append(f"- {say('Gọi tới, kèm số chỗ trong code', 'Calls, with places in the code')}: {', '.join(used)}")
        out.append('')
    for f in data['flows']:
        out += [f"## {say('Dòng dữ liệu', 'Data flow')}: {text(f['name'])} {{#flow-{f['id']}}}", '', text(f['intro']), '']
        for i, (a, b, _, payload, why) in enumerate(f['steps'], 1):
            where = names[a] if a == b else f'{names[a]} → {names[b]}'
            out.append(f'{i}. **{where}** [{text(payload)}]: {text(why)}')
        out += ['', f"{say('Bài học', 'Lesson')}: {text(f['learn'])}", '']
    return '\n'.join(out)


def main():
    data = json.loads((HERE / 'content.json').read_text('utf8'))
    data['stats'], data['calls'] = measure(data['modules'])
    safe = lambda text: text.replace('</', '<\\/')  # noqa: E731
    page = (HERE / 'page.html').read_text('utf8')
    docs = [document(data, lang) for lang in (0, 1)]
    public = dict(data, modules=[{k: v for k, v in m.items() if k != 'match'} for m in data['modules']])
    for mark, value in (('@@DOC_VI@@', docs[0]), ('@@DOC_EN@@', docs[1]),
                        ('@@DATA@@', json.dumps(public, ensure_ascii=False, separators=(',', ':')))):
        page = page.replace(mark, safe(value), 1)
    (OUT / 'system_map.html').write_text(page, 'utf8')
    (OUT / 'system_map_vi.md').write_text(docs[0], 'utf8')
    (OUT / 'system_map_en.md').write_text(docs[1], 'utf8')
    print('BẢN ĐỒ HỆ THỐNG XONG: graphify-out/system_map.html')


if __name__ == '__main__':
    main()
