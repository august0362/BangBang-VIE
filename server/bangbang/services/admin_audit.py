"""Minimal durable operator audit, written with the operation it describes."""
import time

from bangbang.persistence import storage


def ensure_schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS admin_audit_v1 ('
               'request_id TEXT NOT NULL,actor TEXT NOT NULL,recipient TEXT NOT NULL,'
               'action TEXT NOT NULL,created_at INTEGER NOT NULL,result TEXT NOT NULL,'
               'PRIMARY KEY(request_id,action,recipient))')
    db.execute('CREATE TABLE IF NOT EXISTS admin_bulk_mail_v1 ('
               'request_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,created_at INTEGER NOT NULL)')


def bulk_intent(db, request_id, digest, confirmed):
    from bangbang.services.mail_rewards import RewardError
    if not storage.table_exists(db, 'admin_bulk_mail_v1'):
        ensure_schema(db)
    prior = db.execute('SELECT payload_hash FROM admin_bulk_mail_v1 WHERE request_id=?', (request_id,)).fetchone()
    if prior:
        if prior[0] != digest:
            raise RewardError('idempotency_conflict', 'Mã yêu cầu đã gắn với nội dung gửi khác.')
    elif not confirmed:
        raise RewardError('preview_required', 'Hãy kiểm tra và xác nhận nội dung gửi.')
    else:
        db.execute('INSERT INTO admin_bulk_mail_v1 VALUES (?,?,?)', (request_id, digest, int(time.time())))


def record(db, request_id, actor, recipient, action, result):
    if not storage.table_exists(db, 'admin_audit_v1'):
        ensure_schema(db)
    db.execute('INSERT INTO admin_audit_v1 VALUES (?,?,?,?,?,?) '
               'ON CONFLICT(request_id,action,recipient) DO NOTHING',
               (request_id, actor, str(recipient), action, int(time.time()), result))
