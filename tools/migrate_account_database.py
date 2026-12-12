"""Copy a frozen SQLite snapshot to PostgreSQL, or export the live schema back."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import psycopg
from psycopg import sql as pgsql

from bangbang.persistence.postgres import translate_ddl

METADATA = '_bb_sqlite_manifest_v1'
MAIL_TRIGGER = 'offline_mail_send_v1_metadata'
FOLD_ASCII = "translate(name,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')"


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def source_database(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)


def check_sqlite(db):
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise RuntimeError('SQLite integrity check failed')
    if db.execute('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('SQLite foreign-key check failed')


def snapshot(source, destination):
    destination = Path(destination)
    with destination.open('xb'):
        pass
    try:
        with closing(source_database(source)) as src, closing(sqlite3.connect(destination)) as target:
            src.backup(target)
            check_sqlite(target)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def tables_in_order(db, definitions):
    pending = {name: definition for kind, name, definition in definitions if kind == 'table'}
    parents = {name: {r[2] for r in db.execute(f'PRAGMA foreign_key_list({quote(name)})')} - {name}
               for name in pending}
    ordered = []
    while pending:
        ready = [name for name in pending if not (parents[name] & pending.keys())]
        if not ready:
            raise RuntimeError('Unsupported cycle between SQLite foreign keys')
        for name in ready:
            ordered.append((name, pending.pop(name)))
    return ordered


def fingerprint(rows):
    def encode(value):
        if isinstance(value, bytes):
            return {'bytes': value.hex()}
        raise TypeError(type(value).__name__)

    hashes = [hashlib.sha256(json.dumps(tuple(row), ensure_ascii=False, default=encode,
                                       separators=(',', ':')).encode()).digest() for row in rows]
    hashes.sort()
    return len(hashes), hashlib.sha256(b''.join(hashes)).hexdigest()


def verify_rows(sqlite, pg, tables):
    counts = {}
    for name in tables:
        query = f'SELECT * FROM {quote(name)}'
        left, right = fingerprint(sqlite.execute(query)), fingerprint(pg.execute(query))
        if left != right:
            raise RuntimeError(f'Mismatching data in {name}')
        counts[name] = left[0]
    return counts


def add_postgres_trigger(pg, name):
    if name != MAIL_TRIGGER:
        raise RuntimeError('Unmapped SQLite trigger: ' + name)
    pg.execute("""CREATE FUNCTION bb_mail_receipt_metadata() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
          UPDATE offline_mail_send_v1 SET
            profile_id=(SELECT profile_id FROM offline_mail_v1 WHERE id=NEW.mail_id),
            recipient=(SELECT recipient FROM offline_mail_v1 WHERE id=NEW.mail_id),
            claimed_at=(SELECT claimed_at FROM offline_mail_v1 WHERE id=NEW.mail_id)
          WHERE request_id=NEW.request_id;
          RETURN NEW;
        END
        $$""")
    pg.execute('CREATE TRIGGER offline_mail_send_v1_metadata AFTER INSERT ON offline_mail_send_v1 '
               'FOR EACH ROW EXECUTE FUNCTION bb_mail_receipt_metadata()')


def migrate(source, pg):
    with closing(source_database(source)) as sqlite, pg.transaction():
        sqlite.execute('BEGIN')
        check_sqlite(sqlite)
        definitions = sqlite.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE substr(name,1,7) <> 'sqlite_' "
            "AND sql IS NOT NULL ORDER BY name").fetchall()
        if any(kind not in ('table', 'index', 'trigger') for kind, _, _ in definitions):
            raise RuntimeError('Unsupported SQLite schema object')
        if pg.execute('SELECT 1 FROM pg_class WHERE relnamespace=current_schema()::regnamespace '
                      "AND relkind IN ('r','v','m','p','S') LIMIT 1").fetchone():
            raise RuntimeError('PostgreSQL target schema must be empty')
        tables = tables_in_order(sqlite, definitions)
        version = sqlite.execute('PRAGMA user_version').fetchone()[0]
        sequence_check = sqlite.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone()
        sequences = dict(sqlite.execute('SELECT name,seq FROM sqlite_sequence')) if sequence_check else {}
        for name, definition in tables:
            pg.execute(translate_ddl(definition))
            if ' COLLATE NOCASE' in definition.upper():
                if name not in ('guilds', 'guild_teams'):
                    raise RuntimeError('Unmapped SQLite collation: ' + name)
                pg.execute(f'CREATE UNIQUE INDEX {quote(name + "_name_nocase")} '
                           f'ON {quote(name)} (({FOLD_ASCII}))')
        for name, definition in tables:
            quoted = quote(name)
            with pg.cursor().copy(f'COPY {quoted} FROM STDIN') as copy:
                for row in sqlite.execute(f'SELECT * FROM {quoted}'):
                    copy.write_row(row)
            if ' AUTOINCREMENT' in definition.upper():
                high = max(sequences.get(name, 0),
                           pg.execute(f'SELECT COALESCE(MAX(id),0) FROM {quoted}').fetchone()[0])
                pg.execute('SELECT setval(pg_get_serial_sequence(%s,%s),%s,%s)',
                           (quoted, 'id', max(high, 1), bool(high)))
        for kind, name, definition in definitions:
            if kind == 'index':
                pg.execute(translate_ddl(definition))
            if kind == 'trigger':
                add_postgres_trigger(pg, name)
        pg.execute(f'CREATE TABLE {METADATA} (manifest TEXT NOT NULL)')
        pg.execute(f'INSERT INTO {METADATA} VALUES (%s)',
                   (json.dumps({'schema': definitions, 'tables': [n for n, _ in tables],
                                'version': version}, ensure_ascii=False),))
        return verify_rows(sqlite, pg, [name for name, _ in tables])


def reverse(pg, destination):
    destination = Path(destination)
    with destination.open('xb'):
        pass
    try:
        with pg.transaction(), closing(sqlite3.connect(destination)) as db:
            pg.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            manifest = json.loads(pg.execute(f'SELECT manifest FROM {METADATA}').fetchone()[0])
            seen = {r[0] for r in pg.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")}
            if seen != set(manifest['tables']) | {METADATA}:
                raise RuntimeError('Database schema diverged from the migration manifest')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN')
            table_sql = {name: ddl for kind, name, ddl in manifest['schema'] if kind == 'table'}
            for name in manifest['tables']:
                ddl, quoted = table_sql[name], quote(name)
                db.execute(ddl)
                cursor = pg.execute(f'SELECT * FROM {quoted}')
                if [c.name for c in cursor.description] != [r[1] for r in db.execute(f'PRAGMA table_info({quoted})')]:
                    raise RuntimeError('Database columns diverged for ' + name)
                marks = ','.join('?' for _ in cursor.description)
                db.executemany(f'INSERT INTO {quoted} VALUES ({marks})', cursor)
                if ' AUTOINCREMENT' in ddl.upper():
                    seq = pg.execute('SELECT pg_get_serial_sequence(%s,%s)', (quoted, 'id')).fetchone()[0]
                    seq_id = pg.execute('SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n '
                                        'ON n.oid=c.relnamespace WHERE c.oid=%s::regclass', (seq,)).fetchone()
                    last, called = pg.execute(pgsql.SQL('SELECT last_value,is_called FROM {}').format(
                        pgsql.Identifier(*seq_id))).fetchone()
                    if called:
                        db.execute('DELETE FROM sqlite_sequence WHERE name=?', (name,))
                        db.execute('INSERT INTO sqlite_sequence(name,seq) VALUES (?,?)', (name, last))
            for kind, _, ddl in manifest['schema']:
                if kind != 'table':
                    db.execute(ddl)
            db.execute(f'PRAGMA user_version={int(manifest["version"])}')
            check_sqlite(db)
            counts = verify_rows(db, pg, manifest['tables'])
            db.commit()
            return counts
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def backup_postgres(destination):
    destination = Path(destination)
    with destination.open('xb') as output:
        try:
            subprocess.run(['pg_dump', '--format=custom', '--no-owner', '--no-acl'],
                           stdout=output, check=True)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            output.close()
            destination.unlink(missing_ok=True)
            raise


def restore_postgres(source):
    # libpq PG* settings must point to an empty, isolated database.
    with psycopg.connect() as pg:
        if pg.execute("SELECT 1 FROM pg_class WHERE relnamespace=current_schema()::regnamespace "
                      "AND relkind IN ('r','v','m','p','S') LIMIT 1").fetchone():
            raise RuntimeError('Restore database must be empty')
    subprocess.run(['pg_restore', '--no-owner', '--no-acl', '--single-transaction',
                    '--exit-on-error', '--dbname=' + os.environ['PGDATABASE'], str(source)], check=True)


def prepare(source, destination):
    """Evolve a working copy. Keep the frozen source available for rollback."""
    from bangbang.gameplay.modes.entertainment.rewards import _ensure_schema
    from bangbang.services.account_auth import ensure_schema
    from bangbang.services.admin_audit import ensure_schema as ensure_audit
    snapshot(source, destination)
    try:
        with closing(sqlite3.connect(destination)) as db, db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            _ensure_schema(db)
            ensure_schema(db)
            ensure_audit(db)
            check_sqlite(db)
    except BaseException:
        Path(destination).unlink(missing_ok=True)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('snapshot', 'prepare', 'migrate', 'reverse', 'backup', 'restore'))
    parser.add_argument('path', type=Path)
    parser.add_argument('destination', type=Path, nargs='?')
    args = parser.parse_args()
    if args.action in ('snapshot', 'prepare'):
        if args.destination is None:
            parser.error(f'{args.action} requires a destination')
        action = snapshot if args.action == 'snapshot' else prepare
        action(args.path, args.destination)
        return
    if args.action == 'backup':
        backup_postgres(args.path)
        return
    if args.action == 'restore':
        restore_postgres(args.path)
        return
    dsn_file = os.environ.get('BB_MIGRATION_DSN_FILE')
    dsn = (Path(dsn_file).read_text(encoding='utf-8').strip() if dsn_file
           else os.environ.get('BB_MIGRATION_DSN', ''))
    if dsn_file and not dsn:
        raise RuntimeError('BB_MIGRATION_DSN_FILE is empty')
    with psycopg.connect(dsn) as pg:
        if args.action == 'migrate':
            counts = migrate(args.path, pg)
        else:
            counts = reverse(pg, args.path)
    print(json.dumps({'tables': len(counts), 'rows': sum(counts.values()), 'counts': counts}))


if __name__ == '__main__':
    main()
