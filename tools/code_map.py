"""Build the code map for AI agents: graphify-out/ (not on GitHub). No AI tokens are used.

Groups are named after the files they hold most of, so the map and query results can be read at once.
"""
import collections
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'graphify-out'


def graphify(*args):
    if subprocess.run(['graphify', *args], cwd=ROOT).returncode:
        sys.exit('DỪNG: graphify báo lỗi ở bước ' + args[0])


def group_names(nodes):
    """community id -> 'folder: file, file'; equal names get a number."""
    files = collections.defaultdict(collections.Counter)
    for node in nodes:
        if node.get('source_file'):
            files[node['community']][node['source_file']] += 1
    names, used = {}, collections.Counter()
    for community, counts in sorted(files.items()):
        top = [Path(path) for path, _ in counts.most_common(2)]
        name = f"{top[0].parent.name or 'gốc'}: {', '.join(path.stem for path in top)}"
        used[name] += 1
        names[str(community)] = name if used[name] == 1 else f'{name} ({used[name]})'
    return names


def main():
    graphify('update' if (OUT / 'graph.json').exists() else 'extract', '.',
             *([] if (OUT / 'graph.json').exists() else ['--code-only']))
    graphify('cluster-only', '.', '--no-label', '--no-viz')
    nodes = json.loads((OUT / 'graph.json').read_text('utf8'))['nodes']
    (OUT / '.graphify_labels.json').write_text(
        json.dumps(group_names(nodes), ensure_ascii=False, indent=0), 'utf8')
    graphify('cluster-only', '.')
    print('BẢN ĐỒ CODE XONG: graphify-out/graph.html')
    sys.path.insert(0, str(ROOT / 'tools' / 'system_map'))
    import build
    build.main()


if __name__ == '__main__':
    main()
