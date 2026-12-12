// Access Key management panel for restricted online play.
// Plaintext keys are shown only once immediately upon issuance.
const $ = id => document.getElementById(id);
const state = {authenticated: false, busy: false, offset: 0, total: 0, epoch: 0, generation: 0, lastKey: ''};
let core = null;
const node = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
};
const message = (text, error = false) => {
  const el = $('access-key-message');
  if (!el) return;
  el.textContent = text || '';
  el.classList.toggle('is-error', error);
};
const formatStamp = unix => {
  if (!unix) return '—';
  try { return new Date(unix * 1000).toLocaleString('vi-VN'); }
  catch { return String(unix); }
};

function sync() {
  const locked = state.busy || !state.authenticated;
  for (const el of document.querySelectorAll('#access-key-issue-form input, #access-key-issue-form button, #access-key-results button')) {
    el.disabled = locked;
  }
  const issueBtn = $('access-key-issue-submit');
  if (issueBtn) issueBtn.textContent = state.busy ? 'Đang xử lý…' : 'Tạo Access Key mới';
  $('access-key-prev').disabled = locked || state.offset <= 0;
  $('access-key-next').disabled = locked || state.offset + 25 >= state.total;
}

async function loadKeys(reset = false) {
  if (!state.authenticated || !core) return;
  if (reset) state.offset = 0;
  const epoch = ++state.epoch, generation = state.generation, offset = state.offset;
  $('access-key-results').replaceChildren(node('p', 'Đang tải danh sách Access Key…', 'empty'));
  try {
    const query = new URLSearchParams({
      q: $('access-key-query').value.trim(),
      status: $('access-key-status').value || 'all',
      offset: String(offset),
      limit: '25',
    });
    const reply = await core.api(`access_keys?${query}`);
    if (epoch !== state.epoch || generation !== state.generation || !state.authenticated) return;
    const modePill = $('access-key-mode');
    if (modePill) {
      modePill.className = `badge ${reply.require_access_key ? 'badge-good' : 'badge-warn'}`;
      modePill.replaceChildren(
        node('span', null, 'badge-dot'),
        document.createTextNode(reply.require_access_key ? 'Chế độ Online Key: ĐANG BẬT' : 'Chế độ Local (chưa bật --require-access-key)'),
      );
    }
    const box = $('access-key-results');
    box.replaceChildren();
    state.total = reply.total;
    for (const row of reply.rows) {
      const card = node('div', null, `access-key-row${row.status === 'revoked' ? ' is-revoked' : ''}`);
      const info = node('div', null, 'access-key-info');
      const top = node('div', null, 'access-key-top');
      const expired = row.expires_at && row.expires_at <= Date.now() / 1000;
      const statusBadge = expired ? node('span', 'Đã hết hạn', 'badge badge-warn') : row.status === 'revoked'
        ? node('span', 'Đã thu hồi', 'badge badge-crit')
        : row.bound_username
          ? node('span', `Đã gắn · ${row.bound_username}`, 'badge badge-good')
          : node('span', 'Chưa dùng', 'badge badge-warn');
      top.append(node('strong', `${row.key_prefix}${row.label ? ` · ${row.label}` : ''}`, 'mono'), statusBadge);
      info.append(
        top,
        node('span', `ID ${row.key_id} · Lần cuối ${formatStamp(row.last_used_at)}`, 'small muted'),
        node('span', `Hết hạn ${formatStamp(row.expires_at)}`, 'small muted')
      );
      const action = node('button', row.status === 'revoked' ? 'Mở lại' : 'Thu hồi', row.status === 'revoked' ? 'btn btn-good btn-sm' : 'btn btn-danger btn-sm');
      action.type = 'button';
      action.hidden = expired && row.status === 'revoked';
      action.addEventListener('click', () => toggleKey(row));
      card.append(info, action);
      box.append(card);
    }
    if (!reply.rows.length) box.append(node('p', 'Chưa có Access Key nào khớp bộ lọc.', 'empty'));
    $('access-key-count').textContent = reply.total ? `${offset + 1}–${offset + reply.rows.length} / ${reply.total}` : '0 key';
    sync();
  } catch (error) {
    if (epoch === state.epoch && generation === state.generation) {
      $('access-key-results').replaceChildren(node('p', error.message, 'empty'));
    }
  }
}

async function issueKey() {
  if (state.busy || !state.authenticated || !core) return;
  const label = $('access-key-label').value.trim();
  const username = $('access-key-bind-user').value.trim();
  const replace = $('access-key-replace').checked;
  if (replace && (!username || !window.confirm(`Đổi mã truy cập và đăng xuất các phiên của ${username}?`))) return;
  state.busy = true;
  sync();
  message('Đang tạo Access Key…');
  try {
    const body = {label};
    if (username) body.username = username;
    if (replace) body.replace = true;
    const reply = await core.api('access_keys/issue', {method: 'POST', body});
    const record = reply.key_record;
    state.lastKey = record.key || '';
    $('access-key-plaintext').textContent = state.lastKey;
    $('access-key-created').hidden = !state.lastKey;
    $('access-key-label').value = '';
    $('access-key-bind-user').value = '';
    $('access-key-replace').checked = false;
    message(record.bound_username
      ? `Đã tạo Access Key gắn cho ${record.bound_username}. Sao chép ngay vì key chỉ hiện một lần.`
      : 'Đã tạo Access Key mới. Sao chép ngay vì key chỉ hiện một lần.');
    core.onChanged?.();
    await loadKeys(true);
  } catch (error) {
    message(error.message, true);
  } finally {
    state.busy = false;
    sync();
  }
}

async function toggleKey(row) {
  if (state.busy || !state.authenticated || !core) return;
  const revoking = row.status !== 'revoked';
  state.busy = true;
  sync();
  message(revoking ? 'Đang thu hồi Access Key…' : 'Đang mở lại Access Key…');
  try {
    const endpoint = revoking ? 'access_keys/revoke' : 'access_keys/reactivate';
    await core.api(endpoint, {method: 'POST', body: {key_id: row.key_id}});
    message(revoking
      ? `Đã thu hồi key ${row.key_prefix}${row.bound_username ? ` (${row.bound_username} đã bị ngắt phiên)` : ''}.`
      : `Đã mở lại key ${row.key_prefix}.`);
    core.onChanged?.();
    await loadKeys();
  } catch (error) {
    message(error.message, true);
  } finally {
    state.busy = false;
    sync();
  }
}

function setAuthenticated(value) {
  state.authenticated = value;
  state.generation++;
  if (!value) {
    state.lastKey = '';
    $('access-key-created').hidden = true;
    $('access-key-plaintext').textContent = '';
  } else {
    loadKeys();
  }
  sync();
}

function connect(value) {
  core = value;
  sync();
}

$('access-key-issue-form').addEventListener('submit', event => {
  event.preventDefault();
  issueKey();
});
$('access-key-search').addEventListener('submit', event => {
  event.preventDefault();
  loadKeys(true);
});
$('access-key-status').addEventListener('change', () => loadKeys(true));
$('access-key-prev').addEventListener('click', () => {
  state.offset = Math.max(0, state.offset - 25);
  loadKeys();
});
$('access-key-next').addEventListener('click', () => {
  state.offset += 25;
  loadKeys();
});
$('access-key-copy')?.addEventListener('click', async () => {
  if (!state.lastKey) return;
  try {
    await navigator.clipboard.writeText(state.lastKey);
    message('Đã sao chép Access Key vào bộ nhớ tạm.');
  } catch {
    message('Không tự sao chép được. Bôi đen chuỗi key rồi nhấn Ctrl+C.', true);
  }
});

globalThis.bbAdminAccessKeys = {connect, setAuthenticated, sync};
