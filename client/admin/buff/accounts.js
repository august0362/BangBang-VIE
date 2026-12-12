// Local account panel: create, password, ban/unban, soft delete/restore, permanent hard delete, and multi-select bulk actions.
const $ = id => document.getElementById(id);
const STORE = 'bangbang.m31.pending-account.v1';
const MAX_BULK = 50;
const LABELS = {
  create: 'Tạo tài khoản',
  password: 'Đổi mật khẩu',
  reset_email: 'Gửi email đặt lại mật khẩu',
  revoke_sessions: 'Thu hồi phiên đăng nhập',
  ban: 'Khóa tài khoản (Ban)',
  unban: 'Gỡ khóa tài khoản (Unban)',
  delete: 'Xóa mềm (giữ dữ liệu)',
  restore: 'Khôi phục tài khoản',
  hard_delete: 'Xóa vĩnh viễn tài khoản',
};
const BULK_ACTIONS = new Set(['ban', 'unban', 'delete', 'restore', 'hard_delete']);

const state = {
  authenticated: false,
  selected: null,
  selectedMap: new Map(),
  pageRows: [],
  pending: null,
  payload: null,
  proof: null,
  bulkPreview: null,
  bulkPayload: null,
  bulkProof: null,
  busy: false,
  storageFault: false,
  offset: 0,
  total: 0,
  epoch: 0,
  generation: 0,
};
let core = null;

const node = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
};
const message = (text, error = false) => {
  const el = $('account-message');
  el.textContent = text || '';
  el.classList.toggle('is-error', error);
};
const id = () => globalThis.crypto.randomUUID();
const isBulkMode = () => state.selectedMap.size >= 2;
const blocked = () => state.busy || state.storageFault || !!state.pending || !state.authenticated || core?.canChange?.() === false;

function wipeSecrets() {
  state.payload = null;
  state.proof = null;
  state.bulkPreview = null;
  state.bulkPayload = null;
  state.bulkProof = null;
  $('account-password').value = '';
  $('account-password-repeat').value = '';
  $('account-confirm-panel').hidden = true;
  $('account-delete-confirm').value = '';
}

function publicIntent(payload) {
  return {
    request_id: payload.request_id,
    action: payload.action,
    username: payload.username || payload.target.username,
    profile_id: payload.target?.profile_id ?? null,
  };
}

function validPending(value) {
  return value && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).sort().join(',') === 'action,profile_id,request_id,username'
    && typeof value.request_id === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(value.request_id)
    && Object.hasOwn(LABELS, value.action)
    && typeof value.username === 'string' && value.username.length > 0 && value.username.length <= 128
    && (value.profile_id === null || Number.isInteger(value.profile_id) && value.profile_id > 0 && value.profile_id <= 0xffffffff);
}

function persist() {
  const value = JSON.stringify(state.pending);
  sessionStorage.setItem(STORE, value);
  if (sessionStorage.getItem(STORE) !== value) {
    throw new Error('Không lưu được mã thao tác tài khoản. Chưa gửi thay đổi; giữ nguyên tab và kiểm tra bộ nhớ trang.');
  }
}

function clearPending() {
  sessionStorage.removeItem(STORE);
  if (sessionStorage.getItem(STORE) !== null) {
    throw new Error('Server đã xác nhận kết quả nhưng chưa xóa được mã chờ trên tab. Bấm Kiểm tra kết quả để thử lại.');
  }
  state.pending = null;
  wipeSecrets();
}

function restorePending() {
  try {
    const value = sessionStorage.getItem(STORE);
    if (value !== null) {
      const parsed = JSON.parse(value);
      if (!validPending(parsed)) throw new Error('invalid');
      state.pending = parsed;
    }
  } catch {
    state.storageFault = true;
    message('Không đọc được mã thao tác tài khoản cũ. Chưa cho thay đổi tài khoản để tránh lặp; cho phép bộ nhớ trang rồi tải lại.', true);
  }
  if (state.pending || state.storageFault) {
    core?.switchTab?.('accounts');
  }
  renderPending();
}

function renderPending() {
  $('account-pending').hidden = !state.pending;
  if (state.pending) {
    $('account-pending-label').textContent = `${LABELS[state.pending.action]} · ${state.pending.username}${state.pending.profile_id !== null ? ` · ID ${state.pending.profile_id}` : ''}. Kiểm tra kết quả hoặc hủy thao tác chưa thực hiện.`;
    $('account-pending-id').textContent = state.pending.request_id;
  }
  sync();
}

function expectedDeletePhrase() {
  if (state.bulkPreview && state.bulkPayload) {
    const n = Number(state.bulkPreview.eligible_count) || 0;
    if (state.bulkPayload.action === 'hard_delete') return `XOA VINH VIEN ${n} TAI KHOAN`;
    if (state.bulkPayload.action === 'delete') return `XOA ${n} TAI KHOAN`;
    return '';
  }
  if (!state.pending) return '';
  if (state.pending.action === 'hard_delete') return 'XOA VINH VIEN ' + state.pending.username;
  if (state.pending.action === 'delete') return 'XOA ' + state.pending.username;
  return '';
}

function renderSelection() {
  const countSel = state.selectedMap.size;
  if ($('account-selected-count')) {
    $('account-selected-count').textContent = `${countSel} đã chọn`;
  }
  if ($('account-clear-selection')) {
    $('account-clear-selection').hidden = countSel === 0;
  }
  const allOnPageSelected = state.pageRows.length > 0
    && state.pageRows.every(row => state.selectedMap.has(row.username));
  if ($('account-select-page')) {
    $('account-select-page').textContent = allOnPageSelected ? 'Bỏ chọn trang' : 'Chọn trang này';
  }
  const multiBox = $('account-multi-box');
  if (multiBox) {
    multiBox.hidden = countSel === 0;
    $('account-multi-title').textContent = `Đã chọn ${countSel} tài khoản`;
    const chips = $('account-multi-chips');
    chips.replaceChildren();
    for (const [uname, row] of state.selectedMap) {
      const chip = node('span', null, 'selected-chip');
      chip.append(node('span', `${uname}${row.profile_id !== null ? ` (#${row.profile_id})` : ''}`));
      const rm = node('button', '×', 'selected-chip-x');
      rm.type = 'button';
      rm.setAttribute('aria-label', `Bỏ chọn ${uname}`);
      rm.addEventListener('click', () => toggleAccountChecked(row, false));
      chip.append(rm);
      chips.append(chip);
    }
  }
  for (const rowEl of document.querySelectorAll('#account-results .person-check-row')) {
    const uname = rowEl.dataset.username;
    const checked = state.selectedMap.has(uname);
    rowEl.classList.toggle('is-checked', checked);
    const cb = rowEl.querySelector('.row-check');
    if (cb) cb.checked = checked;
    const btn = rowEl.querySelector('.person');
    if (btn) {
      const pressed = checked || (state.selectedMap.size === 0 && state.selected?.username === uname);
      btn.setAttribute('aria-pressed', String(pressed));
    }
  }
}

function sync() {
  const lock = blocked();
  for (const el of document.querySelectorAll('#account-form input, #account-form select, #account-form button, #account-results button, #account-results input')) {
    el.disabled = lock;
  }
  if ($('account-select-page')) $('account-select-page').disabled = lock || !state.pageRows.length;
  if ($('account-clear-selection')) $('account-clear-selection').disabled = lock || !state.selectedMap.size;
  if ($('account-multi-clear')) $('account-multi-clear').disabled = lock;
  if ($('account-send-mail-btn')) {
    const eligibleMail = [...state.selectedMap.values()].some(r => r.profile_id !== null && !r.deleted && !r.banned);
    $('account-send-mail-btn').disabled = lock || !eligibleMail;
  }
  $('account-new').disabled = lock;
  $('account-preview').textContent = state.busy ? 'Đang xử lý…' : 'Kiểm tra trước khi thực hiện';

  const bulkReady = !!(state.bulkPreview && state.bulkPayload && state.bulkProof && state.bulkPreview.eligible_count > 0);
  const singleReady = !!(state.pending && state.payload && state.proof);
  const canConfirm = state.authenticated && !state.busy && !state.storageFault && (bulkReady || singleReady) && core?.canChange?.() !== false;
  const phrase = expectedDeletePhrase();
  $('account-confirm').disabled = !canConfirm || (!!phrase && $('account-delete-confirm').value !== phrase);
  $('account-delete-confirm').disabled = !canConfirm;
  $('account-check').disabled = !state.authenticated || state.busy || !state.pending || state.storageFault;
  $('account-cancel').disabled = $('account-check').disabled;
  $('account-prev').disabled = state.offset <= 0;
  $('account-next').disabled = state.offset + 25 >= state.total;
}

function defaultActionForRows(rows) {
  if (!rows.length) return 'create';
  if (rows.every(r => r.deleted)) return 'restore';
  if (rows.every(r => r.banned && !r.deleted)) return 'unban';
  return 'ban';
}

function formMode() {
  const bulk = isBulkMode();
  const actionSelect = $('account-action');
  for (const opt of actionSelect.options) {
    if (['create', 'password', 'revoke_sessions'].includes(opt.value)) {
      opt.disabled = bulk;
    }
    if (opt.value === 'reset_email') opt.disabled = bulk || !state.selected?.email_verified;
  }
  if (bulk && !BULK_ACTIONS.has(actionSelect.value)) {
    actionSelect.value = defaultActionForRows([...state.selectedMap.values()]);
  }
  const action = actionSelect.value;
  const create = !bulk && action === 'create';
  const needPw = !bulk && (action === 'create' || action === 'password');

  $('account-edit-title').textContent = bulk
    ? `Thao tác hàng loạt (${state.selectedMap.size} tài khoản)`
    : (LABELS[action] || 'Tài khoản');
  if ($('account-username-field')) $('account-username-field').hidden = bulk;
  $('account-username').required = !bulk;
  $('account-password-fields').hidden = !needPw;
  $('account-password').required = needPw;
  $('account-password-repeat').required = needPw;
  if ($('account-ban-fields')) $('account-ban-fields').hidden = action !== 'ban';
  $('account-username').readOnly = !create;

  if (bulk) {
    $('account-selected').textContent = `Đang chọn ${state.selectedMap.size} tài khoản để áp dụng thao tác hàng loạt hoặc gửi thư.`;
  } else if (!create && state.selected) {
    $('account-username').value = state.selected.username;
    const tag = state.selected.deleted ? 'Đã xóa mềm' : state.selected.banned ? `Đang bị Ban (${state.selected.ban_reason || ''})` : 'Đang hoạt động';
    const email = state.selected.email ? `${state.selected.email} (${state.selected.email_verified ? 'đã xác minh' : 'chờ xác minh'})` : 'Chưa liên kết email';
    $('account-selected').textContent = `${state.selected.name || 'Chưa tạo nhân vật'} · ${state.selected.profile_id === null ? 'Chưa có ID nhân vật' : `ID ${state.selected.profile_id}`} · ${tag} · ${email}`;
  } else if (create) {
    $('account-selected').textContent = 'Chỉ tạo tài khoản đăng nhập mới, không cấp thêm đồ hoặc tiền.';
  }
  renderSelection();
  $('account-details').hidden = !state.selected || bulk || !state.authenticated;
  if ($('account-details').hidden) $('account-details').open = false;
  sync();
}

function clearSelection() {
  if (blocked()) return;
  state.selectedMap.clear();
  state.selected = null;
  $('account-action').value = 'create';
  $('account-username').value = '';
  if ($('account-bulk-results')) $('account-bulk-results').hidden = true;
  wipeSecrets();
  formMode();
}

function newAccount() {
  clearSelection();
}

function toggleAccountChecked(row, checked) {
  if (blocked()) return;
  wipeSecrets();
  if ($('account-bulk-results')) $('account-bulk-results').hidden = true;
  if (checked) {
    if (!state.selectedMap.has(row.username) && state.selectedMap.size >= MAX_BULK) {
      message(`Chỉ được chọn tối đa ${MAX_BULK} tài khoản mỗi lần.`, true);
      renderSelection();
      return;
    }
    state.selectedMap.set(row.username, {...row});
  } else {
    state.selectedMap.delete(row.username);
  }
  if (state.selectedMap.size === 1) {
    state.selected = {...[...state.selectedMap.values()][0]};
    $('account-action').value = defaultActionForRows([state.selected]);
  } else if (state.selectedMap.size === 0) {
    state.selected = null;
    $('account-action').value = 'create';
    $('account-username').value = '';
  } else {
    state.selected = null;
    if (!BULK_ACTIONS.has($('account-action').value)) {
      $('account-action').value = defaultActionForRows([...state.selectedMap.values()]);
    }
  }
  message('');
  formMode();
}

function selectAccount(row) {
  if (blocked()) return;
  if (state.selectedMap.size > 0) {
    toggleAccountChecked(row, !state.selectedMap.has(row.username));
    return;
  }
  state.selected = {...row};
  $('account-details').open = false;
  wipeSecrets();
  if ($('account-bulk-results')) $('account-bulk-results').hidden = true;
  $('account-action').value = defaultActionForRows([row]);
  formMode();
}

$('account-details')?.addEventListener('toggle', async event => {
  if (!event.target.open || !state.selected || !state.authenticated) return;
  const username = state.selected.username;
  const output = $('account-detail-data');
  output.textContent = 'Đang tải hồ sơ…';
  try {
    const result = await core.api(`accounts/detail?${new URLSearchParams({username})}`);
    if (state.selected?.username !== username || !event.target.open) return;
    output.replaceChildren(
      node('p', `${result.tanks.length} tank · ${Object.keys(result.inventory).length} ngăn đồ · ${result.matches.length} trận gần đây`),
    );
    for (const [label, data] of [['Tiền tệ', result.currencies], ['Tiến độ', result.progression],
      ['Tank', result.tanks], ['Kho và skin', result.inventory], ['Lịch sử trận', result.matches]]) {
      const section = node('details');
      const pre = node('pre', JSON.stringify(data, null, 2));
      pre.style.cssText = 'max-height:20rem;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere';
      section.append(node('summary', label), pre);
      output.append(section);
    }
  } catch (error) {
    if (state.selected?.username === username) output.textContent = error.message;
  }
});

function selectCurrentPage() {
  if (blocked() || !state.pageRows.length) return;
  wipeSecrets();
  if ($('account-bulk-results')) $('account-bulk-results').hidden = true;
  const allSelected = state.pageRows.every(row => state.selectedMap.has(row.username));
  if (allSelected) {
    for (const row of state.pageRows) state.selectedMap.delete(row.username);
  } else {
    for (const row of state.pageRows) {
      if (!state.selectedMap.has(row.username)) {
        if (state.selectedMap.size >= MAX_BULK) {
          message(`Đã đạt giới hạn tối đa ${MAX_BULK} tài khoản.`, true);
          break;
        }
        state.selectedMap.set(row.username, {...row});
      }
    }
  }
  if (state.selectedMap.size === 1) {
    state.selected = {...[...state.selectedMap.values()][0]};
    $('account-action').value = defaultActionForRows([state.selected]);
  } else if (state.selectedMap.size === 0) {
    state.selected = null;
    $('account-action').value = 'create';
    $('account-username').value = '';
  } else {
    state.selected = null;
    if (!BULK_ACTIONS.has($('account-action').value)) {
      $('account-action').value = defaultActionForRows([...state.selectedMap.values()]);
    }
  }
  formMode();
}

function renderStatusPill(row) {
  if (row.deleted) return node('span', 'Xóa mềm', 'badge badge-crit');
  if (row.banned) return node('span', 'Đang bị Ban', 'badge badge-warn');
  if (row.online) return node('span', 'Online', 'badge badge-good');
  return node('span', 'Hoạt động', 'badge');
}

async function loadAccounts(reset = false) {
  if (!state.authenticated || !core) return;
  if (reset) state.offset = 0;
  const epoch = ++state.epoch, generation = state.generation, offset = state.offset;
  $('account-results').replaceChildren(node('p', 'Đang đọc tài khoản…', 'empty'));
  try {
    const reply = await core.api(`accounts?${new URLSearchParams({
      q: $('account-query').value.trim(),
      status: $('account-status').value || 'active',
      offset: String(offset),
      limit: '25',
    })}`);
    if (epoch !== state.epoch || generation !== state.generation || !state.authenticated) return;
    if (reply.counts) {
      const names = {active: 'Hoạt động', banned: 'Đang bị Ban', deleted: 'Xóa mềm', all: 'Tất cả'};
      for (const btn of document.querySelectorAll('[data-acct-status]')) {
        const key = btn.dataset.acctStatus;
        btn.textContent = `${names[key] || key} (${reply.counts[key] ?? 0})`;
      }
    }
    state.pageRows = reply.rows || [];
    for (const row of state.pageRows) {
      if (state.selectedMap.has(row.username)) {
        state.selectedMap.set(row.username, {...row});
      }
      if (state.selected?.username === row.username) {
        state.selected = {...row};
      }
    }
    const box = $('account-results');
    box.replaceChildren();
    state.total = reply.total;
    for (const row of state.pageRows) {
      const wrap = node('div', null, 'person-check-row');
      wrap.dataset.username = row.username;

      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.className = 'row-check';
      cb.checked = state.selectedMap.has(row.username);
      cb.setAttribute('aria-label', `Chọn ${row.username}`);
      cb.addEventListener('change', () => toggleAccountChecked(row, cb.checked));

      const button = node('button', null, 'person');
      button.type = 'button';
      const top = node('div', null, 'account-row-top');
      top.append(node('strong', row.username), renderStatusPill(row));
      button.append(top);
      button.append(node('span', `${row.name || 'Chưa tạo nhân vật'}${row.profile_id !== null ? ` · ID ${row.profile_id}` : ''}`, 'small muted'));
      if (row.banned && row.ban_reason) {
        button.append(node('span', `Lý do Ban: ${row.ban_reason}`, 'small account-banned'));
      } else if (row.deleted) {
        button.append(node('span', 'Đã xóa mềm · Dữ liệu vẫn giữ', 'small account-deleted'));
      } else if (row.in_progress) {
        button.append(node('span', 'Còn trận đang lưu', 'small muted'));
      }
      button.addEventListener('click', () => selectAccount(row));
      wrap.append(cb, button);
      box.append(wrap);
    }
    if (!state.pageRows.length) box.append(node('p', 'Không có tài khoản khớp bộ lọc.', 'empty'));
    $('account-count').textContent = reply.total ? `${offset + 1}–${offset + state.pageRows.length} / ${reply.total}` : '0 tài khoản';
    renderSelection();
    sync();
  } catch (error) {
    if (epoch === state.epoch && generation === state.generation) {
      $('account-results').replaceChildren(node('p', error.message, 'empty'));
    }
  }
}

function buildSinglePayload() {
  const action = $('account-action').value;
  if (!Object.hasOwn(LABELS, action)) throw new Error('Chọn thao tác hợp lệ.');
  const result = {action, request_id: id()};
  if (action === 'create') {
    result.username = $('account-username').value.trim();
    if (result.username !== '1' && (result.username.length < 3 || result.username.length > 32)) {
      throw new Error('Tên đăng nhập cần 3–32 ký tự.');
    }
  } else {
    const targetRow = state.selected || (state.selectedMap.size === 1 ? [...state.selectedMap.values()][0] : null);
    if (!targetRow) throw new Error('Chọn tài khoản ở danh sách trước.');
    result.target = {
      username: targetRow.username,
      profile_id: targetRow.profile_id,
      revision: targetRow.revision,
    };
  }
  if (action === 'create' || action === 'password') {
    const username = result.username || result.target.username;
    result.password = $('account-password').value;
    if (result.password !== $('account-password-repeat').value) throw new Error('Hai lần nhập mật khẩu chưa giống nhau.');
    if (result.password.length < (username === '1' ? 1 : 6) || result.password.length > 256) {
      throw new Error('Mật khẩu cần ít nhất 6 ký tự (tài khoản test 1 giữ ngoại lệ), tối đa 256 ký tự.');
    }
  } else if (action === 'ban') {
    result.reason = ($('account-ban-reason')?.value || '').trim() || 'Vi phạm quy định server';
    result.duration_hours = Number($('account-ban-hours')?.value || 0);
  }
  return result;
}

function buildBulkPayload() {
  const action = $('account-action').value;
  if (!BULK_ACTIONS.has(action)) throw new Error('Chọn thao tác hàng loạt hợp lệ (Ban, Gỡ Ban, Xóa, Khôi phục).');
  const targets = [...state.selectedMap.values()].map(row => ({
    username: row.username,
    profile_id: row.profile_id,
    revision: row.revision,
  }));
  if (targets.length < 2) throw new Error('Chọn ít nhất 2 tài khoản để thao tác hàng loạt.');
  const result = {action, request_id: id(), targets};
  if (action === 'ban') {
    result.reason = ($('account-ban-reason')?.value || '').trim() || 'Vi phạm quy định server';
    result.duration_hours = Number($('account-ban-hours')?.value || 0);
  }
  return result;
}

function showPreview(reply) {
  $('account-confirm-title').textContent = reply.label;
  $('account-confirm-target').textContent = `${reply.account.username}${reply.account.profile_id !== null ? ` · ${reply.account.name || 'Nhân vật'} · ID ${reply.account.profile_id}` : ''}`;
  $('account-warnings').replaceChildren(...(reply.warnings || []).map(text => node('li', text)));
  const danger = reply.action === 'delete' || reply.action === 'hard_delete' || reply.action === 'ban';
  $('account-confirm-panel').classList.toggle('is-delete', danger);
  const phrase = reply.action === 'hard_delete' ? `XOA VINH VIEN ${reply.account.username}`
    : reply.action === 'delete' ? `XOA ${reply.account.username}` : '';
  $('account-delete-label').hidden = $('account-delete-confirm').hidden = !phrase;
  $('account-delete-label').textContent = phrase ? `Gõ chính xác: ${phrase}` : '';
  $('account-delete-confirm').value = '';
  $('account-confirm-panel').hidden = false;
  sync();
}

function showBulkPreview(reply) {
  $('account-confirm-title').textContent = `${reply.label} hàng loạt (${reply.eligible_count}/${reply.total} hợp lệ)`;
  $('account-confirm-target').textContent = reply.eligible_count > 0
    ? `Sẽ thực hiện trên: ${reply.eligible.map(x => x.username).join(', ')}`
    : 'Không có tài khoản hợp lệ nào để thực hiện.';
  const items = [...(reply.warnings || []).map(text => node('li', text))];
  for (const skip of reply.skipped || []) {
    items.push(node('li', `Bỏ qua ${skip.username}: ${skip.message}`));
  }
  $('account-warnings').replaceChildren(...items);
  const danger = reply.action === 'delete' || reply.action === 'hard_delete' || reply.action === 'ban';
  $('account-confirm-panel').classList.toggle('is-delete', danger);
  const phrase = reply.eligible_count > 0 && reply.action === 'hard_delete'
    ? `XOA VINH VIEN ${reply.eligible_count} TAI KHOAN`
    : reply.eligible_count > 0 && reply.action === 'delete'
      ? `XOA ${reply.eligible_count} TAI KHOAN` : '';
  $('account-delete-label').hidden = $('account-delete-confirm').hidden = !phrase;
  $('account-delete-label').textContent = phrase ? `Gõ chính xác: ${phrase}` : '';
  $('account-delete-confirm').value = '';
  $('account-confirm-panel').hidden = false;
  sync();
}

function renderBulkResults(reply) {
  const host = $('account-bulk-results');
  if (!host) return;
  const rows = reply?.result?.results || [];
  if (!rows.length) {
    host.hidden = true;
    return;
  }
  host.replaceChildren(node('strong', reply.result.message || 'Kết quả xử lý hàng loạt'));
  for (const row of rows) {
    const item = node('div', null, `bulk-result-item ${row.status === 'ok' ? 'is-ok' : 'is-skipped'}`);
    item.append(
      node('strong', row.username),
      node('span', row.status === 'ok' ? 'Thành công' : row.message, 'small muted'),
    );
    host.append(item);
  }
  host.hidden = false;
}

async function finish(reply) {
  if (!state.pending || reply.request_id !== state.pending.request_id || !['completed', 'cancelled'].includes(reply.status)) {
    throw new Error('Biên nhận không khớp thao tác đang chờ.');
  }
  if (reply.status === 'completed' && (reply.action !== state.pending.action
    || reply.result?.operation !== state.pending.action
    || reply.result?.account?.username !== state.pending.username
    || reply.result?.account?.profile_id !== state.pending.profile_id)) {
    throw new Error('Nội dung biên nhận không khớp tài khoản đang chờ.');
  }
  const result = reply.result;
  clearPending();
  renderPending();
  message(reply.status === 'completed' ? result?.message || 'Đã hoàn tất thao tác tài khoản.' : 'Đã hủy thao tác.');
  state.selected = null;
  state.selectedMap.clear();
  $('account-action').value = 'create';
  $('account-username').value = '';
  formMode();
  if (reply.status === 'completed') core.onChanged?.(result);
  await loadAccounts();
}

async function preview() {
  if (blocked()) return;
  if ($('account-bulk-results')) $('account-bulk-results').hidden = true;
  if (isBulkMode()) {
    let intent;
    try { intent = buildBulkPayload(); } catch (error) { message(error.message, true); return; }
    state.busy = true;
    sync();
    message('Đang kiểm tra danh sách tài khoản…');
    const generation = state.generation;
    try {
      const reply = await core.api('accounts/bulk_preview', {method: 'POST', body: intent});
      if (generation !== state.generation || !state.authenticated) return;
      state.bulkPayload = intent;
      state.bulkPreview = reply;
      state.bulkProof = reply.preview_token || null;
      showBulkPreview(reply);
      message(reply.eligible_count > 0
        ? `Kiểm tra xong ${reply.eligible_count}/${reply.total} tài khoản hợp lệ. Bấm Xác nhận thực hiện để áp dụng.`
        : 'Không có tài khoản hợp lệ nào cho thao tác này.', reply.eligible_count === 0);
    } catch (error) {
      wipeSecrets();
      message(error.message, true);
    } finally {
      state.busy = false;
      sync();
    }
    return;
  }

  let intent;
  try { intent = buildSinglePayload(); } catch (error) { message(error.message, true); return; }
  state.pending = publicIntent(intent);
  state.payload = intent;
  try { persist(); } catch (error) { state.storageFault = true; wipeSecrets(); renderPending(); message(error.message, true); return; }
  state.busy = true;
  renderPending();
  message('Đang kiểm tra tài khoản…');
  const generation = state.generation;
  try {
    const reply = await core.api('accounts/preview', {method: 'POST', body: intent});
    if (generation !== state.generation || !state.authenticated) return;
    if (reply.request_id !== state.pending.request_id) throw new Error('Phản hồi không khớp mã thao tác.');
    if (reply.status === 'completed') { await finish(reply); return; }
    if (reply.status !== 'prepared' || !reply.preview_token) throw new Error('Server chưa xác nhận nội dung kiểm tra.');
    state.proof = reply.preview_token;
    showPreview(reply);
    message('Kiểm tra đúng tài khoản và thao tác, rồi bấm Xác nhận thực hiện.');
  } catch (error) {
    wipeSecrets();
    message(`${error.message} Chưa tự thực hiện; bấm Kiểm tra kết quả hoặc Hủy thao tác đang chờ.`, true);
  } finally {
    state.busy = false;
    renderPending();
  }
}

async function execute() {
  if ($('account-confirm').disabled) return;
  if (state.bulkPayload && state.bulkProof && state.bulkPreview) {
    const body = {intent: state.bulkPayload, preview_token: state.bulkProof};
    if (state.bulkPayload.action === 'delete' || state.bulkPayload.action === 'hard_delete') {
      body.confirmation = $('account-delete-confirm').value;
    }
    state.busy = true;
    sync();
    message(`Đang thực hiện ${LABELS[state.bulkPayload.action]} hàng loạt…`);
    try {
      const reply = await core.api('accounts/bulk_execute', {method: 'POST', body, timeout: 45000});
      wipeSecrets();
      renderBulkResults(reply);
      const resRows = reply?.result?.results || [];
      for (const r of resRows) {
        if (r.status === 'ok') state.selectedMap.delete(r.username);
      }
      if (state.selectedMap.size === 1) {
        state.selected = {...[...state.selectedMap.values()][0]};
      } else {
        state.selected = null;
      }
      if (state.selectedMap.size === 0) {
        $('account-action').value = 'create';
        $('account-username').value = '';
      }
      message(reply.result?.message || 'Đã hoàn tất thao tác hàng loạt.', (reply.result?.succeeded || 0) === 0);
      formMode();
      core.onChanged?.({operation: `bulk_${reply.result?.action || ''}`, results: resRows});
      await loadAccounts();
    } catch (error) {
      message(error.message, true);
    } finally {
      state.busy = false;
      sync();
    }
    return;
  }

  if (!state.payload || !state.proof) return;
  try { persist(); } catch (error) { state.storageFault = true; wipeSecrets(); renderPending(); message(error.message, true); return; }
  const body = {intent: state.payload, preview_token: state.proof};
  if (state.payload.action === 'delete' || state.payload.action === 'hard_delete') {
    body.confirmation = $('account-delete-confirm').value;
  }
  state.busy = true;
  sync();
  message('Đang xác nhận thay đổi tài khoản…');
  try {
    const reply = await core.api('accounts/execute', {method: 'POST', body, timeout: 20000});
    await finish(reply);
  } catch (error) {
    message(`${error.message} Không tự gửi lại. Bấm Kiểm tra kết quả hoặc Hủy thao tác cũ rồi thử lại.`, true);
  } finally {
    wipeSecrets();
    state.busy = false;
    renderPending();
  }
}

async function resolve(cancel = false) {
  if (!state.authenticated || state.busy || !state.pending || state.storageFault) return;
  state.busy = true;
  sync();
  try {
    const request_id = state.pending.request_id;
    const reply = cancel
      ? await core.api('accounts/cancel', {method: 'POST', body: {request_id}})
      : await core.api(`accounts/receipt?${new URLSearchParams({request_id})}`);
    if (reply.request_id !== request_id) throw new Error('Biên nhận không khớp mã thao tác.');
    if (['completed', 'cancelled'].includes(reply.status)) { await finish(reply); return; }
    if (!['prepared', 'unknown'].includes(reply.status)) throw new Error('Trạng thái biên nhận không hợp lệ.');
    message(reply.status === 'prepared'
      ? 'Server có yêu cầu đã kiểm tra, chưa xác nhận hoàn tất. Bấm Hủy thao tác để nhập lại.'
      : 'Chưa tìm thấy biên nhận. Bấm Hủy thao tác để mở khóa.');
  } catch (error) {
    message(error.message, true);
  } finally {
    state.busy = false;
    renderPending();
  }
}

function setAuthenticated(value) {
  state.authenticated = value;
  state.generation++;
  if (!value) wipeSecrets();
  else { loadAccounts(); if (state.pending) resolve(); }
  sync();
}

function connect(value) {
  core = value;
  restorePending();
  formMode();
}

$('account-form').addEventListener('submit', event => { event.preventDefault(); preview(); });
$('account-search').addEventListener('submit', event => { event.preventDefault(); loadAccounts(true); });
$('account-status').addEventListener('change', () => loadAccounts(true));
$('account-filter-pills')?.addEventListener('click', event => {
  const btn = event.target.closest('[data-acct-status]');
  if (!btn) return;
  const next = btn.dataset.acctStatus;
  $('account-status').value = next;
  for (const elBtn of document.querySelectorAll('[data-acct-status]')) {
    elBtn.classList.toggle('is-active', elBtn === btn);
  }
  loadAccounts(true);
});
$('account-select-page')?.addEventListener('click', selectCurrentPage);
$('account-clear-selection')?.addEventListener('click', clearSelection);
$('account-multi-clear')?.addEventListener('click', clearSelection);
$('account-send-mail-btn')?.addEventListener('click', () => {
  if (blocked() || !state.selectedMap.size) return;
  core?.selectMailRecipients?.([...state.selectedMap.values()]);
});
$('account-new').addEventListener('click', newAccount);
$('account-action').addEventListener('change', () => {
  wipeSecrets();
  if ($('account-action').value === 'create') $('account-username').value = '';
  formMode();
});
$('account-confirm').addEventListener('click', execute);
$('account-delete-confirm').addEventListener('input', sync);
$('account-check').addEventListener('click', () => resolve());
$('account-cancel').addEventListener('click', () => resolve(true));
$('account-prev').addEventListener('click', () => { state.offset = Math.max(0, state.offset - 25); loadAccounts(); });
$('account-next').addEventListener('click', () => { state.offset += 25; loadAccounts(); });
globalThis.bbAdminAccounts = {connect, setAuthenticated, sync};
