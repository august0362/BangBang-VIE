"""Confirmed local account administration; passwords never enter receipts.

Deletion is explicitly SOFT: credentials cannot authenticate, active admin/mail
lists omit the account, and all game data/settlement receipts retain identity.
Restore keeps the same username/profile.  It does not re-grant starter items.
"""
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata

from bangbang.services import account_lifecycle as lifecycle
from bangbang.services import character_service as characters
from bangbang.services import admin_audit
from bangbang.persistence import storage
from bangbang.services.auth_service import hash_pw
from bangbang.services.mail_rewards import RewardError

REQUEST_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
REVISION = re.compile(r'^[0-9a-f]{64}$')
ACTIONS = {'create', 'password', 'ban', 'unban', 'delete', 'restore', 'hard_delete', 'reset_email', 'revoke_sessions'}
BULK_ACTIONS = {'ban', 'unban', 'delete', 'restore', 'hard_delete'}
MAX_BULK_TARGETS = 50
LABELS = {'create': 'Tạo tài khoản', 'password': 'Đổi mật khẩu',
          'reset_email': 'Gửi email đặt lại mật khẩu', 'revoke_sessions': 'Thu hồi phiên đăng nhập',
          'ban': 'Khóa tài khoản (Ban)', 'unban': 'Gỡ khóa tài khoản (Unban)',
          'delete': 'Xóa mềm (giữ dữ liệu)', 'restore': 'Khôi phục tài khoản',
          'hard_delete': 'Xóa vĩnh viễn tài khoản'}
DEFAULT_BAN_REASON = 'Vi phạm quy định server'


class AccountError(RewardError):
    def __init__(self, code, message, *, status=409):
        super().__init__(code, message)
        self.status = status


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _mac(key, domain, value):
    return hmac.new(key, (domain + '\0' + _json(value)).encode('utf-8'), hashlib.sha256).hexdigest()


def initialize():
    with storage.connection(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS admin_account_deleted_v1 ('
                   'username TEXT PRIMARY KEY,profile_id INTEGER,deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),'
                   'changed_at INTEGER NOT NULL,request_id TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS admin_account_banned_v1 ('
                   'username TEXT PRIMARY KEY,profile_id INTEGER,banned INTEGER NOT NULL CHECK(banned IN (0,1)),'
                   'reason TEXT NOT NULL DEFAULT \'\',expires_at INTEGER,'
                   'changed_at INTEGER NOT NULL,request_id TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS admin_account_operations_v1 ('
                   'request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,action TEXT NOT NULL,'
                   'public_json TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN (\'prepared\',\'completed\',\'cancelled\')),'
                   'result_json TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL)')


def _request_id(value):
    if not isinstance(value, str) or not REQUEST_ID.fullmatch(value):
        raise AccountError('account_request_invalid', 'Mã thao tác tài khoản không hợp lệ.', status=400)
    return value


def _username(value):
    if not isinstance(value, str):
        raise AccountError('account_username_invalid', 'Tên đăng nhập không hợp lệ.', status=400)
    value = value.strip()
    if (value != '1' and not 3 <= len(value) <= 32 or len(value.encode('utf-8')) > 128
            or any(c.isspace() or unicodedata.category(c)[0] == 'C' or c in '<>&' for c in value)):
        raise AccountError('account_username_invalid',
                           'Tên đăng nhập cần 3–32 ký tự, không chứa khoảng trắng/ký tự điều khiển hoặc < > &; tài khoản test 1 được giữ ngoại lệ.', status=400)
    return value


def _password(value, username):
    minimum = 1 if username == '1' else 6
    if (not isinstance(value, str) or not minimum <= len(value) <= 256
            or len(value.encode('utf-8')) > 1024 or '\0' in value):
        raise AccountError('account_password_invalid', f'Mật khẩu cần {minimum}–256 ký tự, tối đa 1.024 byte UTF-8.', status=400)
    return value


def _ban_reason(value):
    if value is None:
        return DEFAULT_BAN_REASON
    if not isinstance(value, str) or any(unicodedata.category(c)[0] == 'C' for c in value):
        raise AccountError('account_ban_reason_invalid', 'Lý do khóa tài khoản không hợp lệ.', status=400)
    cleaned = value.strip()
    if len(cleaned) > 200:
        raise AccountError('account_ban_reason_invalid', 'Lý do khóa tối đa 200 ký tự.', status=400)
    return cleaned or DEFAULT_BAN_REASON


def _ban_hours(value):
    if value is None:
        return 0
    if type(value) is not int or not 0 <= value <= 87600:
        raise AccountError('account_ban_duration_invalid', 'Thời hạn khóa phải là số giờ từ 0 (vĩnh viễn) đến 87.600.', status=400)
    return value


def _validate_target_dict(target):
    if (not isinstance(target, dict) or set(target) != {'username', 'profile_id', 'revision'}
            or not isinstance(target['username'], str) or not 1 <= len(target['username']) <= 128
            or target['profile_id'] is not None and (type(target['profile_id']) is not int or not 0 < target['profile_id'] <= 0xffffffff)
            or not isinstance(target['revision'], str) or not REVISION.fullmatch(target['revision'])):
        raise AccountError('account_target_invalid', 'Chọn lại đúng tài khoản từ danh sách.', status=400)
    return dict(target)


def canonical(body):
    if not isinstance(body, dict) or not isinstance(body.get('action'), str) or body['action'] not in ACTIONS:
        raise AccountError('account_action_invalid', 'Chọn chức năng tài khoản hợp lệ.', status=400)
    action = body['action']
    if action == 'create':
        expected = {'action', 'request_id', 'username', 'password'}
        allowed_extra = set()
    elif action == 'password':
        expected = {'action', 'request_id', 'target', 'password'}
        allowed_extra = set()
    elif action == 'ban':
        expected = {'action', 'request_id', 'target'}
        allowed_extra = {'reason', 'duration_hours'}
    else:
        expected = {'action', 'request_id', 'target'}
        allowed_extra = set()
    keys = set(body)
    if not expected <= keys or not keys <= (expected | allowed_extra):
        raise AccountError('account_payload_invalid', 'Nội dung thao tác tài khoản không hợp lệ.', status=400)
    result = dict(action=action, request_id=_request_id(body['request_id']))
    if action == 'create':
        username = _username(body['username'])
        result['username'] = username
    else:
        target = _validate_target_dict(body['target'])
        username = target['username']
        result['target'] = target
    if action in ('create', 'password'):
        result['password'] = _password(body['password'], username)
    elif action == 'ban':
        result['reason'] = _ban_reason(body.get('reason'))
        result['duration_hours'] = _ban_hours(body.get('duration_hours'))
    return result


def fingerprint(key, payload):
    # Keyed digest prevents the operation table becoming an unsalted password
    # oracle.  No plaintext password, salted login hash or key is returned.
    return _mac(key, 'm31-account-intent-v1', payload)


def canonical_bulk(body):
    if not isinstance(body, dict) or not isinstance(body.get('action'), str) or body['action'] not in BULK_ACTIONS:
        raise AccountError('account_action_invalid', 'Chọn chức năng thao tác hàng loạt hợp lệ.', status=400)
    action = body['action']
    expected = {'action', 'request_id', 'targets'}
    allowed_extra = {'reason', 'duration_hours'} if action == 'ban' else set()
    keys = set(body)
    if not expected <= keys or not keys <= (expected | allowed_extra):
        raise AccountError('account_payload_invalid', 'Nội dung thao tác hàng loạt không hợp lệ.', status=400)
    targets = body['targets']
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_BULK_TARGETS:
        raise AccountError('account_targets_invalid', f'Chọn từ 1 đến {MAX_BULK_TARGETS} tài khoản.', status=400)
    normalized_targets, seen = [], set()
    for item in targets:
        target = _validate_target_dict(item)
        if target['username'] in seen:
            raise AccountError('account_target_duplicate', f'Tài khoản {target["username"]} bị trùng trong danh sách chọn.', status=400)
        seen.add(target['username'])
        normalized_targets.append(target)
    normalized_targets.sort(key=lambda t: t['username'])
    result = dict(action=action, request_id=_request_id(body['request_id']), targets=normalized_targets)
    if action == 'ban':
        result['reason'] = _ban_reason(body.get('reason'))
        result['duration_hours'] = _ban_hours(body.get('duration_hours'))
    return result


def bulk_fingerprint(key, payload):
    return _mac(key, 'm31-account-bulk-intent-v1', payload)


def _record(db, username):
    row = db.execute('SELECT u.username,u.salt,u.pw,u.created,c.profile_id,w.state,w.arena '
                     'FROM users u LEFT JOIN characters c ON c.username=u.username '
                     'LEFT JOIN worlds w ON w.profile_id=c.profile_id WHERE u.username=?', (username,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    if storage.table_exists(db, 'account_auth_v1'):
        auth = db.execute('SELECT email_norm,verified_at FROM account_auth_v1 WHERE username=?',
                          (username,)).fetchone()
        if auth:
            result.update(email=auth['email_norm'], email_verified=bool(auth['verified_at']))
    result['deleted'] = lifecycle.is_deleted(db, username)
    ban = lifecycle.ban_info(db, username)
    result['banned'] = ban is not None
    result['ban_reason'] = ban['reason'] if ban else ''
    result['ban_expires_at'] = ban['expires_at'] if ban else None
    result['world'] = json.loads(result['state']) if result['state'] is not None else None
    if result['profile_id'] is not None and not isinstance(result['world'], dict):
        raise AccountError('account_data_invalid', 'Dữ liệu nhân vật không hợp lệ; chưa thay đổi tài khoản.')
    return result


def _public(record, key):
    world = record['world'] or {}
    revision = _mac(key, 'm31-account-revision-v1', [
        record['username'], record['created'], record['salt'], record['pw'],
        record['profile_id'], world.get('char_uuid'), world.get('name'),
        record['deleted'], record['banned'], record['ban_reason'], record['ban_expires_at'],
        record.get('email'), record.get('email_verified'),
    ])
    status = 'deleted' if record['deleted'] else 'banned' if record['banned'] else 'active'
    return dict(username=record['username'], profile_id=record['profile_id'], name=world.get('name'),
                created_at=record['created'], deleted=record['deleted'], banned=record['banned'],
                ban_reason=record['ban_reason'], ban_expires_at=record['ban_expires_at'],
                status=status, revision=revision,
                email=record.get('email'), email_verified=bool(record.get('email_verified')),
                online=bool(record['profile_id'] is not None and characters.profile_is_online(record['profile_id'])),
                in_progress=bool(world.get('battle') or world.get('tank_selection') or record['arena']))


def accounts(db, key, query='', status='active', offset=0, limit=25):
    if status not in ('active', 'banned', 'deleted', 'all'):
        raise AccountError('account_filter_invalid', 'Bộ lọc tài khoản không hợp lệ.', status=400)
    query = query.casefold()
    rows = []
    counts = {'all': 0, 'active': 0, 'banned': 0, 'deleted': 0}
    for entry in db.execute('SELECT username FROM users ORDER BY lower(username),username'):
        record = _record(db, entry[0])
        item = _public(record, key)
        counts['all'] += 1
        counts[item['status']] += 1
        if status != 'all' and item['status'] != status:
            continue
        if query and not any(query in str(item[field] or '').casefold()
                             for field in ('username', 'profile_id', 'name', 'email')):
            continue
        rows.append(item)
    return dict(rows=rows[offset:offset + limit], total=len(rows), offset=offset, limit=limit, counts=counts)


def detail(db, username, key):
    record = _record(db, username)
    if not record:
        raise AccountError('account_missing', 'Không tìm thấy tài khoản.', status=404)
    result = dict(account=_public(record, key), inventory={}, currencies=[], tanks=[], progression={}, matches=[])
    ident = record['profile_id']
    if ident is None:
        return result
    world = record['world'] or {}
    result['progression'] = {field: world[field] for field in ('level', 'vip_level', 'military_star') if field in world}
    with storage.for_profile(ident):
        for field, setting in (('inventory', 'inventory'), ('currencies', 'cosmetic_shop_profile')):
            row = db.execute('SELECT value FROM settings WHERE name=?', (storage.setting_key(setting),)).fetchone()
            if row:
                value = json.loads(row[0])
                result[field] = value if field == 'inventory' else value.get('currency', [])
    result['tanks'] = [dict(row) for row in db.execute('SELECT tank_id,uuid,ordinal FROM garage '
                                                     'WHERE profile_id=? ORDER BY ordinal', (ident,))]
    for name, table in (('quests', 'quest_progress_v1'), ('achievements', 'achievement_progress_v1')):
        if storage.table_exists(db, table):
            result['progression'][name] = db.execute(f'SELECT count(*) FROM {table} WHERE profile_id=?', (ident,)).fetchone()[0]
    if storage.table_exists(db, 'match_history'):
        result['matches'] = [dict(ended_ms=row['ended_ms'], summary=json.loads(row['summary']))
                             for row in db.execute('SELECT ended_ms,summary FROM match_history '
                                                   'WHERE profile_id=? ORDER BY ended_ms DESC LIMIT 25', (ident,))]
    return result


def _target(db, key, payload):
    expected = payload.get('target')
    username = payload.get('username') if expected is None else expected['username']
    record = _record(db, username)
    if payload['action'] == 'create':
        if record is None and lifecycle.is_deleted(db, username):
            raise AccountError('account_deleted_name', 'Tên này thuộc tài khoản đã xóa mềm nhưng thiếu dữ liệu gốc. Chưa tạo đè tài khoản.')
        if record:
            if record['deleted']:
                message = 'Tên này đã được xóa mềm. Chọn Khôi phục để dùng lại đúng dữ liệu cũ.'
            elif record['banned']:
                message = 'Tên đăng nhập này đang bị khóa (Ban).'
            else:
                message = 'Tên đăng nhập đã tồn tại.'
            raise AccountError('account_exists', message)
        return None
    if record is None:
        raise AccountError('account_missing', 'Tài khoản không còn tồn tại. Tải lại danh sách.')
    current = _public(record, key)
    if current['profile_id'] != expected['profile_id'] or not secrets.compare_digest(current['revision'], expected['revision']):
        raise AccountError('account_changed', 'Tài khoản đã thay đổi từ lúc chọn. Hủy thao tác chờ rồi chọn lại.')
    return record


def _conditions(db, payload, record, *, held=False):
    action = payload['action']
    if action == 'create':
        return
    if action == 'reset_email':
        from bangbang.services.account_auth import _smtp_settings
        if record['deleted'] or record['banned'] or not record.get('email_verified'):
            raise AccountError('account_email_unavailable', 'Tài khoản cần email đã xác minh và đang hoạt động.')
        if _smtp_settings() is None:
            raise AccountError('smtp_unavailable', 'Chưa cấu hình dịch vụ gửi email.', status=503)
    if action == 'restore' and not record['deleted']:
        raise AccountError('account_not_deleted', 'Tài khoản này đang hoạt động; không cần khôi phục.')
    if action == 'unban' and not record['banned']:
        raise AccountError('account_not_banned', 'Tài khoản này không bị khóa (Ban).')
    if action in ('password', 'delete', 'ban') and record['deleted']:
        raise AccountError('account_deleted', 'Khôi phục tài khoản trước khi thực hiện thao tác này.')
    if action == 'ban' and record['banned']:
        raise AccountError('account_already_banned', 'Tài khoản này đã bị khóa (Ban) rồi.')
    ident = record['profile_id']
    if action in ('ban', 'delete', 'hard_delete') and (ident == storage.PROFILE_ID or record['username'] == 'danchoi36'):
        raise AccountError('account_legacy_protected', 'Không khóa hoặc xóa tài khoản gốc dùng cho dữ liệu nền/migration. Vẫn có thể đổi mật khẩu khi đã đóng game.')
    if ident is None:
        return
    if action in ('password', 'delete', 'hard_delete') and not held and characters.profile_is_online(ident):
        raise AccountError('account_online', 'Nhân vật đang mở trong game. Đóng phiên game rồi kiểm tra lại.')
    world = record['world']
    if action in ('password', 'delete', 'hard_delete') and (world.get('battle') or world.get('tank_selection') or record['arena']):
        raise AccountError('account_in_progress', 'Nhân vật còn trận hoặc chọn tank đang lưu. Vào game, kết thúc/rời trận về sảnh rồi đóng game.')
    if action in ('delete', 'hard_delete'):
        if lifecycle.has_table(db, 'guild_members') and db.execute('SELECT 1 FROM guild_members WHERE profile=?', (ident,)).fetchone():
            raise AccountError('account_guild_member', 'Nhân vật còn trong Guild. Chuyển quyền trưởng nếu cần và rời Guild trong game trước khi xóa.')


def _operation(db, request_id):
    row = db.execute('SELECT * FROM admin_account_operations_v1 WHERE request_id=?', (request_id,)).fetchone()
    return dict(row) if row else None


def _receipt(row):
    result = dict(request_id=row['request_id'], status=row['status'], action=row['action'],
                  summary=json.loads(row['public_json']))
    if row['result_json'] is not None:
        result['result'] = json.loads(row['result_json'])
    return result


def receipt(request_id):
    request_id = _request_id(request_id)
    with storage.connection() as db:
        row = _operation(db, request_id)
    return _receipt(row) if row else dict(request_id=request_id, status='unknown')


def _warnings_for(payload):
    action = payload['action']
    if action == 'ban':
        hours = payload.get('duration_hours', 0)
        dur = f'trong {hours} giờ' if hours else 'vĩnh viễn'
        return [f'Khóa tài khoản {dur} (lý do: {payload["reason"]}), thu hồi toàn bộ phiên và ngắt kết nối ngay lập tức.']
    if action == 'unban':
        return ['Gỡ trạng thái khóa (Ban) để người chơi có thể đăng nhập lại bình thường.']
    if action == 'hard_delete':
        return [
            'XÓA VĨNH VIỄN sẽ xóa toàn bộ tài khoản, nhân vật, gara tank, túi đồ, thư và lịch sử đấu.',
            'Hành động này KHÔNG THỂ KHÔI PHỤC và Access Key gắn kèm sẽ bị thu hồi.',
        ]
    if action == 'delete':
        return ['Xóa mềm sẽ khóa đăng nhập và ẩn tài khoản khỏi danh sách hoạt động; toàn bộ đồ, nhân vật, thư và biên nhận được giữ để khôi phục.']
    if action == 'restore':
        return ['Giữ nguyên tài khoản/nhân vật và dữ liệu cũ; không cấp lại vật phẩm khởi đầu.']
    if action == 'password':
        return ['Thu hồi các phiên web và mã đăng nhập game cũ; đăng nhập lại bằng mật khẩu mới.']
    if action == 'reset_email':
        return ['Gửi liên kết một lần đến email đã xác minh. Phiên cũ sẽ bị thu hồi khi người chơi đặt lại mật khẩu.']
    if action == 'revoke_sessions':
        return ['Đăng xuất toàn bộ phiên và ngắt kết nối game của tài khoản.']
    return ['Chỉ tạo tên đăng nhập và mật khẩu. Nhân vật được tạo theo thiết lập hiện có ở lần vào game đầu tiên; không buff thêm đồ.']


def preview(body, key):
    payload = canonical(body)
    digest = fingerprint(key, payload)
    username = payload.get('username') or payload['target']['username']
    with lifecycle.account_lock(username), storage.connection(write=True) as db:
        prior = _operation(db, payload['request_id'])
        if prior and prior['status'] == 'cancelled':
            raise AccountError('account_operation_cancelled', 'Thao tác này đã hủy; không được dùng lại mã cũ.')
        if prior and not secrets.compare_digest(prior['fingerprint'], digest):
            raise AccountError('account_idempotency_conflict', 'Mã thao tác đã gắn với nội dung khác; kiểm tra biên nhận cũ trước.')
        if prior and prior['status'] == 'completed':
            return _receipt(prior), None
        record = _target(db, key, payload)
        _conditions(db, payload, record)
        account = _public(record, key) if record else dict(username=username, profile_id=None, name=None)
        summary = dict(action=payload['action'], label=LABELS[payload['action']], account=account,
                       warnings=_warnings_for(payload))
        if prior is None:
            now = int(time.time())
            db.execute('INSERT INTO admin_account_operations_v1 VALUES(?,?,?,?,\'prepared\',NULL,?,?)',
                       (payload['request_id'], digest, payload['action'], _json(summary), now, now))
        result = dict(request_id=payload['request_id'], status='prepared', **summary)
    return result, digest


def cancel(request_id):
    request_id = _request_id(request_id)
    with storage.connection(write=True) as db:
        row = _operation(db, request_id)
        if row is None:
            # A request may not have reached preview() yet.  Persisting the
            # cancellation first also rejects that late preview/execute.
            now = int(time.time())
            db.execute('INSERT INTO admin_account_operations_v1 VALUES(?,?,?, ?,\'cancelled\',NULL,?,?)',
                       (request_id, '', '', '{}', now, now))
        elif row['status'] == 'prepared':
            db.execute('UPDATE admin_account_operations_v1 SET status=\'cancelled\',updated_at=? WHERE request_id=?',
                       (int(time.time()), request_id))
        return _receipt(_operation(db, request_id))


def _hard_delete_rows(db, username, ident, now):
    if ident is not None:
        lifecycle.record_max_profile_id(db, ident)
    db.execute('DELETE FROM sessions WHERE username=?', (username,))
    if lifecycle.has_table(db, 'access_keys_v1'):
        db.execute(
            "UPDATE access_keys_v1 SET bound_username=NULL,status='revoked',revoked_at=? WHERE bound_username=?",
            (now, username),
        )
    if ident is not None:
        for table, col in (
            ('offline_mail_v1', 'profile_id'),
            ('guild_applications', 'profile'),
            ('guild_invites', 'profile'),
            ('guild_members', 'profile'),
            ('rank_entries', 'profile_id'),
            ('rank_entries', 'owner_id'),
            ('match_history', 'profile_id'),
            ('garage', 'profile_id'),
            ('characters', 'profile_id'),
            ('worlds', 'profile_id'),
        ):
            if lifecycle.has_table(db, table):
                db.execute(f'DELETE FROM {table} WHERE {col}=?', (ident,))
        if lifecycle.has_table(db, 'settings'):
            db.execute(
                'DELETE FROM settings WHERE name LIKE ? OR name=? OR name=?',
                (f'profile:{ident}:%', f'starter_ash_v1:{ident}', f'inventory_slots:{ident}'),
            )
    if lifecycle.has_table(db, 'admin_account_deleted_v1'):
        db.execute('DELETE FROM admin_account_deleted_v1 WHERE username=?', (username,))
    if lifecycle.has_table(db, 'admin_account_banned_v1'):
        db.execute('DELETE FROM admin_account_banned_v1 WHERE username=?', (username,))
    db.execute('DELETE FROM users WHERE username=?', (username,))


_ACTION_MESSAGES = {
    'create': 'Đã tạo tài khoản; đăng nhập game để tạo nhân vật.',
    'password': 'Đã đổi mật khẩu và thu hồi phiên đăng nhập cũ.',
    'reset_email': 'Đã tiếp nhận yêu cầu gửi email đặt lại mật khẩu.',
    'revoke_sessions': 'Đã thu hồi toàn bộ phiên đăng nhập.',
    'ban': 'Đã khóa tài khoản (Ban) và thu hồi toàn bộ phiên đăng nhập.',
    'unban': 'Đã gỡ khóa tài khoản (Unban); người chơi có thể đăng nhập lại.',
    'delete': 'Đã xóa mềm: không thể đăng nhập, dữ liệu được giữ để khôi phục.',
    'restore': 'Đã khôi phục đúng tài khoản và dữ liệu cũ; hãy đăng nhập lại.',
    'hard_delete': 'Đã xóa vĩnh viễn tài khoản và toàn bộ dữ liệu liên quan.',
}


def _apply_account_mutation(db, key, action, payload, username, record, now, *, lock_held=False):
    pre_snapshot = _public(record, key) if record else None
    kick_live = False
    revoke = None
    has_auth = storage.table_exists(db, 'account_auth_v1')
    if action in ('create', 'password') and has_auth:
        from bangbang.services.account_auth import _hash, _set_password, normalize_username
        password = payload['password']
        if len(password) < 12:
            raise AccountError('account_password_invalid', 'Mật khẩu cần ít nhất 12 ký tự.', status=400)
        digest = _hash(password)
        if action == 'create':
            normalized = normalize_username(username)
            if db.execute('SELECT 1 FROM account_auth_v1 WHERE username_norm=?', (normalized,)).fetchone():
                raise AccountError('account_exists', 'Tên tài khoản đã được sử dụng.')
            db.execute('INSERT INTO users VALUES(?,?,?,?)', (username, '', digest, now))
            db.execute('INSERT INTO account_auth_v1(username,username_norm,password_required) VALUES (?,?,1)',
                       (username, normalized))
        else:
            _set_password(db, username, digest)
            kick_live = True
    elif action == 'revoke_sessions':
        kick_live = True
    elif action == 'create':
        salt = secrets.token_hex(16)
        db.execute('INSERT INTO users VALUES(?,?,?,?)', (username, salt, hash_pw(payload['password'], salt), now))
    elif action == 'password':
        salt = secrets.token_hex(16)
        db.execute('UPDATE users SET salt=?,pw=? WHERE username=?', (salt, hash_pw(payload['password'], salt), username))
    elif action in ('delete', 'restore'):
        db.execute('INSERT INTO admin_account_deleted_v1 VALUES(?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET '
                   'profile_id=excluded.profile_id,deleted=excluded.deleted,changed_at=excluded.changed_at,request_id=excluded.request_id',
                   (username, record['profile_id'], int(action == 'delete'), now, payload['request_id']))
    elif action == 'ban':
        hours = payload.get('duration_hours', 0)
        expires_at = (now + hours * 3600) if hours > 0 else None
        db.execute('INSERT INTO admin_account_banned_v1 VALUES(?,?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET '
                   'profile_id=excluded.profile_id,banned=excluded.banned,reason=excluded.reason,'
                   'expires_at=excluded.expires_at,changed_at=excluded.changed_at,request_id=excluded.request_id',
                   (username, record['profile_id'], 1, payload['reason'], expires_at, now, payload['request_id']))
        kick_live = True
    elif action == 'unban':
        db.execute('INSERT INTO admin_account_banned_v1 VALUES(?,?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET '
                   'profile_id=excluded.profile_id,banned=0,reason=\'\','
                   'expires_at=NULL,changed_at=excluded.changed_at,request_id=excluded.request_id',
                   (username, record['profile_id'], 0, '', None, now, payload['request_id']))
    elif action == 'hard_delete':
        _hard_delete_rows(db, username, record['profile_id'], now)
        kick_live = True
    if action not in ('create', 'hard_delete', 'reset_email'):
        db.execute('DELETE FROM sessions WHERE username=?', (username,))
        revoke = record['profile_id']
    elif action == 'hard_delete':
        revoke = record['profile_id']
    if action == 'hard_delete':
        account_view = dict(pre_snapshot, deleted=True, banned=False, status='deleted',
                            online=False, in_progress=False, hard_deleted=True)
    else:
        account_view = _public(_record(db, username), key)
        if lock_held or action == 'ban':
            account_view['online'] = False
    return account_view, revoke, kick_live


def execute(body, key, proof_check, *, actor='local-admin'):
    if not isinstance(body, dict) or set(body) - {'intent', 'preview_token', 'confirmation'} or not {'intent', 'preview_token'} <= set(body):
        raise AccountError('account_payload_invalid', 'Nội dung xác nhận tài khoản không hợp lệ.', status=400)
    payload = canonical(body['intent'])
    digest = fingerprint(key, payload)
    username = payload.get('username') or payload['target']['username']
    action = payload['action']
    lock = None
    revoke = None
    kick_live = False
    notification = None
    with lifecycle.account_lock(username):
        try:
            # Read only the immutable target identity before acquiring the
            # native profile lock. Never wait for that lock while holding a
            # SQLite writer: live GATE owns profile->DB in that order.
            with storage.connection() as db:
                prior = _operation(db, payload['request_id'])
                if prior and prior['status'] == 'completed':
                    if not secrets.compare_digest(prior['fingerprint'], digest):
                        raise AccountError('account_idempotency_conflict', 'Mã thao tác đã gắn với nội dung khác.')
                    return dict(_receipt(prior), duplicate=True)
                if prior is None or prior['status'] != 'prepared':
                    raise AccountError('account_operation_cancelled', 'Không có thao tác đã kiểm tra còn hiệu lực; chưa thay đổi tài khoản.')
                if not secrets.compare_digest(prior['fingerprint'], digest):
                    raise AccountError('account_idempotency_conflict', 'Nội dung xác nhận không khớp nội dung đã kiểm tra.')
                if not proof_check(body['preview_token'], digest):
                    raise AccountError('account_preview_required', 'Xác nhận đã hết hạn/đổi phiên. Hủy thao tác chờ rồi nhập lại; chưa đổi tài khoản.')
                record = _target(db, key, payload)
                _conditions(db, payload, record)
            if action not in ('ban', 'revoke_sessions', 'reset_email') and record and record['profile_id'] is not None:
                try:
                    lock = characters.acquire(record['profile_id'])
                except ValueError as exc:
                    raise AccountError('account_online', 'Nhân vật vừa mở trong game. Đóng phiên game rồi kiểm tra lại.') from exc
            with storage.connection(write=True) as db:
                # Cancel and execute serialize on this same prepared row.
                prior = _operation(db, payload['request_id'])
                if prior['status'] != 'prepared':
                    if prior['status'] == 'completed':
                        return dict(_receipt(prior), duplicate=True)
                    raise AccountError('account_operation_cancelled', 'Thao tác đã được hủy; chưa thay đổi tài khoản.')
                record = _target(db, key, payload)
                _conditions(db, payload, record, held=True)
                if action == 'delete' and body.get('confirmation') != 'XOA ' + username:
                    raise AccountError('account_confirmation_required', 'Gõ đúng XOA và tên đăng nhập để xác nhận xóa mềm.', status=400)
                if action == 'hard_delete' and body.get('confirmation') != 'XOA VINH VIEN ' + username:
                    raise AccountError('account_confirmation_required', 'Gõ đúng XOA VINH VIEN và tên đăng nhập để xác nhận xóa vĩnh viễn.', status=400)
                now = int(time.time())
                if action == 'reset_email':
                    from bangbang.services.account_auth import _issue
                    notification = (record['email'], 'reset', _issue(db, username, record['email'], 'reset'))
                    account_view = _public(record, key)
                else:
                    account_view, revoke, kick_live = _apply_account_mutation(
                        db, key, action, payload, username, record, now, lock_held=(lock is not None)
                    )
                result = dict(operation=action, account=account_view, message=_ACTION_MESSAGES[action])
                admin_audit.record(db, payload['request_id'], actor, username, action,
                                   'queued' if notification else 'ok')
                db.execute('UPDATE admin_account_operations_v1 SET status=\'completed\',result_json=?,updated_at=? WHERE request_id=?',
                           (_json(result), now, payload['request_id']))
                response = dict(_receipt(_operation(db, payload['request_id'])), duplicate=False)
            if notification:
                from bangbang.services.account_auth import queue_mail
                queue_mail(*notification)
            if kick_live:
                try:
                    from bangbang.services import game_server_controller
                    game_server_controller.kick_user_live(username)
                except Exception:
                    pass
            return response
        finally:
            if revoke is not None:
                characters.invalidate_profile_sessions(revoke)
            if lock is not None:
                lock.release()


def bulk_preview(body, key):
    payload = canonical_bulk(body)
    digest = bulk_fingerprint(key, payload)
    action = payload['action']
    eligible, skipped = [], []
    with storage.connection(write=True) as db:
        prior = _operation(db, payload['request_id'])
        if prior and prior['status'] == 'cancelled':
            raise AccountError('account_operation_cancelled', 'Thao tác hàng loạt này đã hủy; không được dùng lại mã cũ.')
        if prior and not secrets.compare_digest(prior['fingerprint'], digest):
            raise AccountError('account_idempotency_conflict', 'Mã thao tác đã gắn với nội dung khác; kiểm tra biên nhận cũ trước.')
        if prior and prior['status'] == 'completed':
            return _receipt(prior), None
        for target in payload['targets']:
            single = dict(action=action, request_id=payload['request_id'], target=target)
            if action == 'ban':
                single['reason'] = payload['reason']
                single['duration_hours'] = payload['duration_hours']
            try:
                record = _target(db, key, single)
                _conditions(db, single, record)
                pub = _public(record, key)
                eligible.append(dict(username=pub['username'], profile_id=pub['profile_id'],
                                     name=pub['name'], status=pub['status']))
            except AccountError as exc:
                skipped.append(dict(username=target['username'], profile_id=target['profile_id'],
                                    code=exc.code, message=str(exc)))
        summary = dict(
            action=action,
            label=LABELS[action],
            total=len(payload['targets']),
            eligible_count=len(eligible),
            skipped_count=len(skipped),
            eligible=eligible,
            skipped=skipped,
            warnings=_warnings_for(payload),
        )
        if prior is None:
            now = int(time.time())
            db.execute('INSERT INTO admin_account_operations_v1 VALUES(?,?,?,?,\'prepared\',NULL,?,?)',
                       (payload['request_id'], digest, f'bulk_{action}', _json(summary), now, now))
        else:
            db.execute('UPDATE admin_account_operations_v1 SET public_json=?,updated_at=? WHERE request_id=?',
                       (_json(summary), int(time.time()), payload['request_id']))
        result = dict(request_id=payload['request_id'], status='prepared', **summary)
    return result, (digest if eligible else None)


def bulk_execute(body, key, proof_check, *, actor='local-admin'):
    if not isinstance(body, dict) or set(body) - {'intent', 'preview_token', 'confirmation'} or not {'intent', 'preview_token'} <= set(body):
        raise AccountError('account_payload_invalid', 'Nội dung xác nhận thao tác hàng loạt không hợp lệ.', status=400)
    payload = canonical_bulk(body['intent'])
    digest = bulk_fingerprint(key, payload)
    action = payload['action']
    with storage.connection() as db:
        prior = _operation(db, payload['request_id'])
        if prior and prior['status'] == 'completed':
            if not secrets.compare_digest(prior['fingerprint'], digest):
                raise AccountError('account_idempotency_conflict', 'Mã thao tác đã gắn với nội dung khác.')
            return dict(_receipt(prior), duplicate=True)
        if prior is None or prior['status'] != 'prepared':
            raise AccountError('account_operation_cancelled', 'Không có thao tác hàng loạt đã kiểm tra còn hiệu lực.')
        if not secrets.compare_digest(prior['fingerprint'], digest):
            raise AccountError('account_idempotency_conflict', 'Nội dung xác nhận không khớp nội dung đã kiểm tra.')
        if not proof_check(body['preview_token'], digest):
            raise AccountError('account_preview_required', 'Xác nhận đã hết hạn hoặc đổi phiên. Kiểm tra lại trước khi thực hiện.')
        expected_eligible = json.loads(prior['public_json']).get('eligible_count', 0)
        if expected_eligible <= 0:
            raise AccountError('account_bulk_empty', 'Không có tài khoản hợp lệ nào để thực hiện.', status=400)
        if action == 'delete' and body.get('confirmation') != f'XOA {expected_eligible} TAI KHOAN':
            raise AccountError('account_confirmation_required', f'Gõ đúng XOA {expected_eligible} TAI KHOAN để xác nhận xóa mềm.', status=400)
        if action == 'hard_delete' and body.get('confirmation') != f'XOA VINH VIEN {expected_eligible} TAI KHOAN':
            raise AccountError('account_confirmation_required', f'Gõ đúng XOA VINH VIEN {expected_eligible} TAI KHOAN để xác nhận xóa vĩnh viễn.', status=400)

    results = []
    succeeded = 0
    skipped = 0
    for target in payload['targets']:
        username = target['username']
        single = dict(action=action, request_id=payload['request_id'], target=target)
        if action == 'ban':
            single['reason'] = payload['reason']
            single['duration_hours'] = payload['duration_hours']
        lock = None
        revoke = None
        kick_live = False
        with lifecycle.account_lock(username):
            try:
                with storage.connection() as db:
                    record = _target(db, key, single)
                    _conditions(db, single, record)
                if action != 'ban' and record and record['profile_id'] is not None:
                    try:
                        lock = characters.acquire(record['profile_id'])
                    except ValueError as exc:
                        raise AccountError('account_online', 'Nhân vật vừa mở trong game. Đóng phiên game rồi thử lại.') from exc
                with storage.connection(write=True) as db:
                    record = _target(db, key, single)
                    _conditions(db, single, record, held=True)
                    now = int(time.time())
                    account_view, revoke, kick_live = _apply_account_mutation(
                        db, key, action, single, username, record, now, lock_held=(lock is not None)
                    )
                    admin_audit.record(db, payload['request_id'], actor, username, action, 'ok')
                succeeded += 1
                results.append(dict(username=username, profile_id=target['profile_id'],
                                    status='ok', message=_ACTION_MESSAGES[action], account=account_view))
            except AccountError as exc:
                skipped += 1
                results.append(dict(username=username, profile_id=target['profile_id'],
                                    status='skipped', code=exc.code, message=str(exc)))
            finally:
                if revoke is not None:
                    characters.invalidate_profile_sessions(revoke)
                if lock is not None:
                    lock.release()
        if kick_live:
            try:
                from bangbang.services import game_server_controller
                game_server_controller.kick_user_live(username)
            except Exception:
                pass

    now = int(time.time())
    summary_msg = f'Đã xử lý {succeeded}/{len(payload["targets"])} tài khoản' + (f' (bỏ qua {skipped}).' if skipped else '.')
    result = dict(
        operation=f'bulk_{action}',
        action=action,
        total=len(payload['targets']),
        succeeded=succeeded,
        skipped=skipped,
        results=results,
        message=summary_msg,
    )
    with storage.connection(write=True) as db:
        db.execute('UPDATE admin_account_operations_v1 SET status=\'completed\',result_json=?,updated_at=? WHERE request_id=?',
                   (_json(result), now, payload['request_id']))
        receipt_row = _receipt(_operation(db, payload['request_id']))
    return dict(receipt_row, duplicate=False)
