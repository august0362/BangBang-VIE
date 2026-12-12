"""Server CLI for issuing, listing, revoking, and reactivating 1:1 Access Keys."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = ROOT / 'server'
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


def _configure_db(db_arg: str | None) -> Path:
    if db_arg:
        target = Path(db_arg).resolve()
    elif os.environ.get('BB_DATABASE'):
        target = Path(os.environ['BB_DATABASE']).resolve()
    else:
        target = (ROOT / 'data' / 'bangbang.sqlite3').resolve()
    os.environ['BB_DATABASE'] = str(target)
    from bangbang.persistence import storage
    storage._resolved_database.cache_clear()
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Bang Bang Online Access Key manager')
    parser.add_argument('--database', help='Path to runtime SQLite database (defaults to BB_DATABASE or data/bangbang.sqlite3)')
    parser.add_argument('--json', action='store_true', help='Output JSON')
    sub = parser.add_subparsers(dest='command', required=True)

    p_issue = sub.add_parser('issue', help='Issue one or more Access Keys')
    p_issue.add_argument('--label', default='', help='Recipient note / label')
    p_issue.add_argument('--username', default=None, help='Optional existing username to bind 1:1')
    p_issue.add_argument('--replace', action='store_true', help='Replace the current key and revoke sessions for --username')
    p_issue.add_argument('--count', type=int, default=1, help='Number of unbound keys to issue')

    p_list = sub.add_parser('list', help='List issued Access Keys')
    p_list.add_argument('--status', default='all', choices=['all', 'active', 'revoked', 'unused', 'bound', 'expired'])
    p_list.add_argument('--query', default='', help='Filter by key_id, prefix, label, or username')
    p_list.add_argument('--limit', type=int, default=50)

    p_revoke = sub.add_parser('revoke', help='Revoke a key by key_id or bound username')
    p_revoke.add_argument('target', help='key_id or bound username')

    p_reactivate = sub.add_parser('reactivate', help='Reactivate a revoked key by key_id or bound username')
    p_reactivate.add_argument('target', help='key_id or bound username')

    args = parser.parse_args(argv)
    from bangbang.persistence import storage
    if args.database and storage.postgres_configured():
        parser.error('--database is for SQLite only. Unset the PostgreSQL configuration first.')
    db_path = _configure_db(args.database)
    if not storage.postgres_configured() and not db_path.is_file():
        print(f'Database not found: {db_path}', file=sys.stderr)
        return 1

    from bangbang.services import access_keys

    if args.command == 'issue':
        if args.username and args.count != 1:
            print('--count cannot be > 1 when --username is specified.', file=sys.stderr)
            return 2
        if args.replace and not args.username:
            parser.error('--replace requires --username')
        if args.count < 1 or args.count > 100:
            print('--count must be between 1 and 100.', file=sys.stderr)
            return 2
        created = [access_keys.issue_key(label=args.label, username=args.username, replace=args.replace)
                   for _ in range(args.count)]
        if args.json:
            print(json.dumps({'keys': created}, ensure_ascii=False, indent=2))
        else:
            for item in created:
                who = f" -> user={item['bound_username']}" if item['bound_username'] else ''
                lbl = f" ({item['label']})" if item['label'] else ''
                print(f"{item['key']}  [id={item['key_id']}{who}{lbl}]")
        return 0

    if args.command == 'list':
        result = access_keys.list_keys(query=args.query, status=args.status, limit=args.limit)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            if not result['rows']:
                print('No Access Keys found.')
                return 0
            for row in result['rows']:
                who = row['bound_username'] or '-'
                lbl = row['label'] or '-'
                print(f"{row['key_id']}  {row['key_prefix']}  status={row['status']}  user={who}  label={lbl}")
        return 0

    if args.command == 'revoke':
        key_id = access_keys.find_key_id(args.target) or args.target
        record = access_keys.revoke_key(key_id)
        if args.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        else:
            print(f"Revoked {record['key_id']} ({record['key_prefix']}) user={record['bound_username'] or '-'}")
        return 0

    if args.command == 'reactivate':
        key_id = access_keys.find_key_id(args.target) or args.target
        record = access_keys.reactivate_key(key_id)
        if args.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        else:
            print(f"Reactivated {record['key_id']} ({record['key_prefix']}) user={record['bound_username'] or '-'}")
        return 0

    return 1


if __name__ == '__main__':
    raise SystemExit(main())
