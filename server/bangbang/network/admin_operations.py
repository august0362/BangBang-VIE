"""Admin operations shared by the local HTTP UI and one-shot SSH requests."""
from __future__ import annotations

import hashlib
import re
import time
from urllib.parse import parse_qs, urlsplit

from bangbang.persistence import storage
from bangbang.services import mail_rewards
from bangbang.services import admin_audit
from bangbang.services import mail_service as offline_mail
from bangbang.services.mail_rewards import RewardError


PREFIX = '/api/admin/'
_REQUEST_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


class AdminError(RewardError):
    def __init__(self, status, code, message, details=None):
        super().__init__(code, message, details)
        self.status = status


def _query(query, allowed):
    values = parse_qs(query, keep_blank_values=True, max_num_fields=8)
    if set(values) - allowed or any(len(v) != 1 for v in values.values()):
        raise AdminError(400, 'query_invalid', 'Bộ lọc quản trị không hợp lệ.')
    return {k: v[0] for k, v in values.items()}


def _page(values, default=25, maximum=100):
    try:
        offset, limit = int(values.get('offset', '0')), int(values.get('limit', str(default)))
    except ValueError as exc:
        raise AdminError(400, 'query_invalid', 'Phân trang không hợp lệ.') from exc
    if not 0 <= offset <= 0x7fffffff or not 1 <= limit <= maximum:
        raise AdminError(400, 'query_invalid', 'Phân trang vượt giới hạn.')
    return offset, limit


def perform(method, target, body, access, session):
    try:
        parsed = urlsplit(target)
        path = parsed.path
        mutation = method == 'POST'
        actor = getattr(access, 'actor', 'local-admin')
        if path == PREFIX + 'accounts' and not mutation:
            from bangbang.services import admin_accounts
            values = _query(parsed.query, {'q', 'status', 'offset', 'limit'})
            offset, limit = _page(values, maximum=100)
            query = values.get('q', '').strip()
            if len(query) > 128:
                raise AdminError(400, 'query_invalid', 'Từ khóa tài khoản quá dài.')
            with storage.connection() as db:
                result = admin_accounts.accounts(db, access.secret_hash, query, values.get('status', 'active'), offset, limit)
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'accounts/detail' and not mutation:
            from bangbang.services import admin_accounts
            values = _query(parsed.query, {'username'})
            username = values.get('username', '')
            if not 1 <= len(username) <= 128 or '\0' in username:
                raise AdminError(400, 'query_invalid', 'Cần chọn một tài khoản.')
            with storage.connection() as db:
                result = admin_accounts.detail(db, username, access.secret_hash)
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'accounts/receipt' and not mutation:
            from bangbang.services import admin_accounts
            values = _query(parsed.query, {'request_id'})
            return (200, dict(ok=True, **admin_accounts.receipt(values.get('request_id'))))
        if path == PREFIX + 'accounts/preview' and mutation:
            from bangbang.services import admin_accounts
            result, payload_hash = admin_accounts.preview(body, access.secret_hash)
            proof, expiry = access.prove(session, payload_hash) if payload_hash else (None, None)
            return (200, dict(ok=True, preview_token=proof, expires_at=expiry, **result))
        if path == PREFIX + 'accounts/execute' and mutation:
            from bangbang.services import admin_accounts
            result = admin_accounts.execute(body, access.secret_hash,
                                            lambda proof, digest: access.check_proof(session, proof, digest),
                                            actor=actor)
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'accounts/bulk_preview' and mutation:
            from bangbang.services import admin_accounts
            result, payload_hash = admin_accounts.bulk_preview(body, access.secret_hash)
            proof, expiry = access.prove(session, payload_hash) if payload_hash else (None, None)
            return (200, dict(ok=True, preview_token=proof, expires_at=expiry, **result))
        if path == PREFIX + 'accounts/bulk_execute' and mutation:
            from bangbang.services import admin_accounts
            result = admin_accounts.bulk_execute(body, access.secret_hash,
                                                 lambda proof, digest: access.check_proof(session, proof, digest),
                                                 actor=actor)
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'accounts/cancel' and mutation:
            from bangbang.services import admin_accounts
            if set(body) != {'request_id'}:
                raise AdminError(400, 'payload_invalid', 'Nội dung hủy thao tác tài khoản không hợp lệ.')
            return (200, dict(ok=True, **admin_accounts.cancel(body['request_id'])))
        if path == PREFIX + 'access_keys' and not mutation:
            from bangbang.services import access_keys, game_server_controller
            values = _query(parsed.query, {'q', 'status', 'offset', 'limit'})
            offset, limit = _page(values, maximum=100)
            query = values.get('q', '').strip()
            if len(query) > 128:
                raise AdminError(400, 'query_invalid', 'Từ khóa Access Key quá dài.')
            try:
                result = access_keys.list_keys(query, values.get('status', 'all'), offset, limit)
            except ValueError as exc:
                raise AdminError(400, 'access_key_invalid', str(exc)) from exc
            return (200, dict(ok=True, require_access_key=game_server_controller.effective_require_access_key(), **result))
        if path == PREFIX + 'access_keys/issue' and mutation:
            from bangbang.services import access_keys
            if set(body) - {'label', 'username', 'replace'}:
                raise AdminError(400, 'payload_invalid', 'Nội dung tạo Access Key không hợp lệ.')
            label = body.get('label', '')
            username = body.get('username')
            replace = body.get('replace', False)
            if (not isinstance(label, str) or (username is not None and not isinstance(username, str))
                    or not isinstance(replace, bool)):
                raise AdminError(400, 'payload_invalid', 'Ghi chú hoặc tên tài khoản không hợp lệ.')
            try:
                key_record = access_keys.issue_key(label=label, username=username, replace=replace)
            except ValueError as exc:
                raise AdminError(400, 'access_key_invalid', str(exc)) from exc
            return (200, dict(ok=True, key_record=key_record))
        if path == PREFIX + 'access_keys/revoke' and mutation:
            from bangbang.services import access_keys
            if set(body) != {'key_id'} or not isinstance(body.get('key_id'), str):
                raise AdminError(400, 'payload_invalid', 'Thiếu mã định danh Access Key cần thu hồi.')
            try:
                key_record = access_keys.revoke_key(body['key_id'])
            except ValueError as exc:
                raise AdminError(400, 'access_key_invalid', str(exc)) from exc
            return (200, dict(ok=True, key_record=key_record))
        if path == PREFIX + 'access_keys/reactivate' and mutation:
            from bangbang.services import access_keys
            if set(body) != {'key_id'} or not isinstance(body.get('key_id'), str):
                raise AdminError(400, 'payload_invalid', 'Thiếu mã định danh Access Key cần mở lại.')
            try:
                key_record = access_keys.reactivate_key(body['key_id'])
            except ValueError as exc:
                raise AdminError(400, 'access_key_invalid', str(exc)) from exc
            return (200, dict(ok=True, key_record=key_record))
        if path == PREFIX + 'recipients' and not mutation:
            values = _query(parsed.query, {'q', 'offset', 'limit'})
            offset, limit = _page(values, maximum=100)
            query = values.get('q', '').strip()
            if len(query) > 128:
                raise AdminError(400, 'query_invalid', 'Từ khóa quá dài.')
            with storage.connection() as db:
                result = offline_mail.recipients(db, query, offset, limit)
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'catalog' and not mutation:
            values = _query(parsed.query, {'q', 'category', 'offset', 'limit'})
            offset, limit = _page(values, 100, 200)
            category, query = values.get('category', 'all'), values.get('q', '').casefold()
            if category not in {'all', *(k for k, _ in mail_rewards.CATEGORIES)} or len(query) > 128:
                raise AdminError(400, 'query_invalid', 'Bộ lọc danh mục không hợp lệ.')
            category_order = {k: idx for idx, (k, _) in enumerate(mail_rewards.CATEGORIES)}
            with storage.connection() as db:
                available = mail_rewards.catalog(db)
            selected = sorted((r for r in available.values() if (category == 'all' or category == r['category']) and
                               (not query or query in r['name'].casefold() or query in str(r['id']).casefold())),
                              key=lambda r: (category_order.get(r['category'], 99), r['name'].casefold(), str(r['id'])))
            return (200, dict(ok=True, rows=selected[offset:offset + limit], total=len(selected),
                                           offset=offset, limit=limit,
                                           categories=[dict(id=k, label=v) for k, v in mail_rewards.CATEGORIES]))
        if path == PREFIX + 'mail/preview' and mutation:
            payload = offline_mail.canonical(body)
            with storage.connection() as db:
                db.execute('BEGIN')
                result = offline_mail.preview(db, payload)
                db.commit()
            proof, expiry = access.prove(session, offline_mail.digest(payload)) if result['can_send'] else (None, None)
            return (200, dict(ok=True, preview_token=proof, expires_at=expiry, **result))
        if path == PREFIX + 'mail/send' and mutation:
            if set(body) != {'recipient', 'subject', 'body', 'rewards', 'request_id', 'preview_token'}:
                raise AdminError(400, 'payload_invalid', 'Nội dung gửi thư không hợp lệ.')
            request_id = body['request_id']
            if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
                raise AdminError(400, 'request_id_invalid', 'Mã yêu cầu không hợp lệ.')
            payload = offline_mail.canonical({k: body[k] for k in ('recipient', 'subject', 'body', 'rewards')})
            payload_hash = offline_mail.digest(payload)
            with storage.connection(write=True) as db:
                # The persisted idempotency lookup is always first, including
                # after re-auth/restart. Proof is required only for a NEW send.
                previous = offline_mail.send_receipt(db, request_id, payload_hash)
                if previous is not None:
                    result = previous
                else:
                    valid = access.check_proof(session, body['preview_token'], payload_hash)
                    result = offline_mail.send(db, payload, request_id, proof_checked=valid)
                    admin_audit.record(db, request_id, actor, result['recipient']['id'], 'mail_send', 'sent')
            offline_mail.notify_from_admin(result['recipient']['id'])
            return (200, dict(ok=True, **result))
        if path == PREFIX + 'mail/bulk_preview' and mutation:
            payload = offline_mail.canonical_bulk(body)
            with storage.connection() as db:
                db.execute('BEGIN')
                result = offline_mail.bulk_preview(db, payload)
                db.commit()
            proof, expiry = access.prove(session, offline_mail.digest(payload)) if result['can_send'] else (None, None)
            return (200, dict(ok=True, preview_token=proof, expires_at=expiry, **result))
        if path == PREFIX + 'mail/bulk_send' and mutation:
            if set(body) != {'recipients', 'subject', 'body', 'rewards', 'request_id', 'preview_token'}:
                raise AdminError(400, 'payload_invalid', 'Nội dung gửi thư hàng loạt không hợp lệ.')
            request_id = body['request_id']
            if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
                raise AdminError(400, 'request_id_invalid', 'Mã yêu cầu không hợp lệ.')
            bulk_payload = offline_mail.canonical_bulk({k: body[k] for k in ('recipients', 'subject', 'body', 'rewards')})
            bulk_hash = offline_mail.digest(bulk_payload)
            proof_valid = access.check_proof(session, body['preview_token'], bulk_hash)
            with storage.connection(write=True) as db:
                admin_audit.bulk_intent(db, request_id, bulk_hash, proof_valid)
            results = []
            notify_ids = []
            sent_count = 0
            duplicate_count = 0
            skipped_count = 0
            for rec in bulk_payload['recipients']:
                sub_req_id = 'bm_' + hashlib.sha256(f"{request_id}:{rec['id']}".encode('utf-8')).hexdigest()[:32]
                single_payload = offline_mail.canonical({
                    'recipient': rec,
                    'subject': bulk_payload['subject'],
                    'body': bulk_payload['body'],
                    'rewards': bulk_payload['rewards'],
                })
                single_hash = offline_mail.digest(single_payload)
                with storage.connection(write=True) as db:
                    previous = offline_mail.send_receipt(db, sub_req_id, single_hash)
                    if previous is not None:
                        duplicate_count += 1
                        results.append(dict(id=rec['id'], name=rec['name'], status='duplicate',
                                            mail_id=previous['mail_id']))
                    else:
                        try:
                            res = offline_mail.send(db, single_payload, sub_req_id, proof_checked=True)
                            admin_audit.record(db, request_id, actor, rec['id'], 'mail_bulk_send', 'sent')
                            sent_count += 1
                            notify_ids.append(rec['id'])
                            results.append(dict(id=rec['id'], name=rec['name'], status='sent',
                                                mail_id=res['mail_id']))
                        except RewardError as exc:
                            if exc.code == 'preview_required' and sent_count == 0 and duplicate_count == 0:
                                raise
                            skipped_count += 1
                            admin_audit.record(db, request_id, actor, rec['id'], 'mail_bulk_send', exc.code)
                            results.append(dict(id=rec['id'], name=rec['name'], status='skipped',
                                                code=exc.code, message=str(exc)))
            for pid in notify_ids:
                offline_mail.notify_from_admin(pid)
            return (200, dict(
                ok=True,
                request_id=request_id,
                total=len(bulk_payload['recipients']),
                sent_count=sent_count,
                duplicate_count=duplicate_count,
                skipped_count=skipped_count,
                results=results,
            ))
        if path == PREFIX + 'overview' and not mutation:
            from bangbang.services import access_keys, admin_accounts, game_server_controller, server_telemetry
            from bangbang.application import logging_config as server_logging
            if parsed.query:
                raise AdminError(400, 'query_invalid', 'Tổng quan không nhận tham số URL.')
            started = time.monotonic()
            srv = game_server_controller.game_status()
            srv['status_latency_ms'] = round((time.monotonic() - started) * 1000, 1)
            if (srv.get('database') or {}).get('status') == 'offline':
                return (200, dict(ok=True, server=srv, accounts={}, access_keys={}, matches={},
                                  logging=server_logging.status()))
            with storage.connection() as db:
                acct_summary = admin_accounts.accounts(db, access.secret_hash, '', 'all', 0, 1)['counts']
            match_stats = server_telemetry.tank_winrates(include_bots=False)
            key_all = access_keys.list_keys('', 'all', 0, 1)['total']
            key_bound = access_keys.list_keys('', 'bound', 0, 1)['total']
            key_unused = access_keys.list_keys('', 'unused', 0, 1)['total']
            key_revoked = access_keys.list_keys('', 'revoked', 0, 1)['total']
            return (200, dict(
                ok=True,
                server=srv,
                accounts=acct_summary,
                access_keys=dict(total=key_all, bound=key_bound, unused=key_unused, revoked=key_revoked),
                matches=dict(total=match_stats['total_matches'], total_picks=match_stats['total_picks']),
                logging=server_logging.status(),
            ))
        if path == PREFIX + 'analytics/players' and not mutation:
            from bangbang.services import game_server_controller, server_telemetry
            values = _query(parsed.query, {'window'})
            try:
                window = int(values.get('window', '3600'))
            except ValueError as exc:
                raise AdminError(400, 'query_invalid', 'Khoảng thời gian biểu đồ không hợp lệ.') from exc
            srv = game_server_controller.game_status()
            live_online = srv['online_count'] if srv['reachable'] else 0
            data = server_telemetry.player_history(window, live_online=live_online)
            return (200, dict(ok=True, server_state=srv['state'], **data))
        if path == PREFIX + 'analytics/winrates' and not mutation:
            from bangbang.services import server_telemetry
            values = _query(parsed.query, {'include_bots', 'ranked_only', 'days', 'q'})
            include_bots = values.get('include_bots', '0') == '1'
            ranked_only = values.get('ranked_only', '0') == '1'
            try:
                days = int(values.get('days', '0'))
            except ValueError as exc:
                raise AdminError(400, 'query_invalid', 'Bộ lọc ngày không hợp lệ.') from exc
            if days not in (0, 7, 30):
                raise AdminError(400, 'query_invalid', 'Khoảng ngày chỉ nhận 0, 7 hoặc 30.')
            query = values.get('q', '').strip()
            if len(query) > 128:
                raise AdminError(400, 'query_invalid', 'Từ khóa tìm kiếm quá dài.')
            data = server_telemetry.tank_winrates(
                include_bots=include_bots, ranked_only=ranked_only, days=days, query=query
            )
            return (200, dict(ok=True, **data))
        if path == PREFIX + 'server/start' and mutation:
            from bangbang.services import game_server_controller
            if set(body) - {'require_access_key', 'require_login'}:
                raise AdminError(400, 'payload_invalid', 'Tham số khởi động server không hợp lệ.')
            req_key = body.get('require_access_key')
            req_login = body.get('require_login')
            if (req_key is not None and type(req_key) is not bool) or (req_login is not None and type(req_login) is not bool):
                raise AdminError(400, 'payload_invalid', 'Cờ cấu hình khởi động phải là boolean.')
            try:
                srv = game_server_controller.start_game_server(require_access_key=req_key, require_login=req_login)
            except RuntimeError as exc:
                raise AdminError(500, 'server_start_failed', str(exc)) from exc
            return (200, dict(ok=True, server=srv))
        if path == PREFIX + 'server/stop' and mutation:
            from bangbang.services import game_server_controller
            if body:
                raise AdminError(400, 'payload_invalid', 'Lệnh tắt server không nhận tham số dư.')
            try:
                srv = game_server_controller.stop_game_server()
            except RuntimeError as exc:
                raise AdminError(500, 'server_stop_failed', str(exc)) from exc
            return (200, dict(ok=True, server=srv))
        if path == PREFIX + 'server/restart' and mutation:
            from bangbang.services import game_server_controller
            if body:
                raise AdminError(400, 'payload_invalid', 'Lệnh khởi động lại không nhận tham số dư.')
            try:
                srv = game_server_controller.restart_game_server()
            except RuntimeError as exc:
                raise AdminError(500, 'server_restart_failed', str(exc)) from exc
            return (200, dict(ok=True, server=srv))
        if path == PREFIX + 'server/maintenance' and mutation:
            from bangbang.services import game_server_controller
            if set(body) - {'enabled', 'message', 'allow_admin', 'kick_active'} or 'enabled' not in body:
                raise AdminError(400, 'payload_invalid', 'Nội dung bật/tắt bảo trì không hợp lệ.')
            if type(body['enabled']) is not bool:
                raise AdminError(400, 'payload_invalid', 'Trạng thái bảo trì phải là boolean.')
            msg = body.get('message', '')
            allow_admin = body.get('allow_admin', True)
            kick_active = body.get('kick_active', True)
            if not isinstance(msg, str) or type(allow_admin) is not bool or type(kick_active) is not bool:
                raise AdminError(400, 'payload_invalid', 'Thông số bảo trì không hợp lệ.')
            srv = game_server_controller.set_maintenance_mode(
                body['enabled'], message=msg, allow_admin=allow_admin, kick_active=kick_active
            )
            return (200, dict(ok=True, server=srv))
        raise AdminError(404, 'route_missing', 'Không có chức năng quản trị này.')
    except Exception as exc:
        return error_result(exc, method, target)


def error_result(exc, method, path):
    if isinstance(exc, RewardError):
        status = getattr(exc, 'status', 409 if exc.code in ('idempotency_conflict', 'recipient_changed',
                                                          'already_owned', 'bag_full', 'wallet_overflow',
                                                          'preview_required') else 400)
        error = exc.envelope()
        not_created = getattr(exc, 'send_not_created_request_id', None)
        if (400 <= status < 500 and method == 'POST' and
                urlsplit(path).path == PREFIX + 'mail/send' and
                isinstance(not_created, str) and _REQUEST_ID.fullmatch(not_created)):
            error.update(not_created=True, request_id=not_created)
        return (status, dict(ok=False, error=error))
    if isinstance(exc, ValueError):
        return (400, dict(ok=False, error=dict(code='request_invalid', message='Yêu cầu quản trị không hợp lệ.')))
    # Keep private inputs out of HTTP errors.
    return (500, dict(ok=False, error=dict(code='admin_error', message='Không hoàn tất thao tác. Giữ nguyên mã yêu cầu và thử lại để kiểm tra biên nhận.')))
