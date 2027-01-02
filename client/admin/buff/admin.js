// Bang Bang Admin Control orchestrator, navigation, visual reward catalog & idempotent mail compose.
const $ = id => document.getElementById(id);
const count = value => Number(value).toLocaleString('vi-VN');
const node = (tag, text, className) => {
  const result = document.createElement(tag);
  if (text != null) result.textContent = text;
  if (className) result.className = className;
  return result;
};

const STORE = 'bangbang.m29.pending-mail.v1';
const TAB_STORE = 'bangbang.admin.tab.v2';
const MAX_BULK_RECIPIENTS = 50;
const PAGE_META = {
  dashboard: ['Dashboard', 'Giám sát server, người chơi và cân bằng tank.'],
  winrates: ['Tỉ lệ thắng & Cân bằng', 'Thống kê tỉ lệ thắng, tỉ lệ chọn và KDA từng tank.'],
  mail: ['Tiếp tế qua thư', 'Chọn người nhận, cấp Xu vàng / Xu khóa / Bạc, nguyên liệu, tank và skin.'],
  accounts: ['Quản lý tài khoản', 'Tạo tài khoản, đổi mật khẩu, khóa (Ban), xóa mềm hoặc xóa vĩnh viễn.'],
  keys: ['Access Key Online', 'Quản lý mã truy cập 1:1 cho server online.'],
  system: ['Điều khiển Server & Log', 'Chế độ bảo trì (Server OFF), thông số hệ thống và ghi log chẩn đoán.'],
};

let unlockKeyPath = '';

const state = {
  csrf: '',
  authenticated: false,
  recipient: null,
  recipients: new Map(),
  recipientPageRows: [],
  cart: new Map(),
  preview: null,
  bulkPreview: null,
  intent: null,
  sending: false,
  previewing: false,
  recipientOffset: 0,
  catalogOffset: 0,
  recipientTotal: 0,
  catalogTotal: 0,
  recipientEpoch: 0,
  catalogEpoch: 0,
  generation: 0,
  storageFault: false,
  pendingNotice: '',
  activeTab: 'dashboard',
  currencies: new Map(),
};

const utf8 = value => new TextEncoder().encode(value).length;
const keyFor = row => `${row.kind}:${row.id}`;
const id = () => globalThis.crypto?.randomUUID?.() || `${Date.now().toString(16)}-${Array.from(globalThis.crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16)).join('-')}`;
const locked = () => state.sending || state.previewing || !!state.intent || state.storageFault;
const message = (text, error = false, target = 'global-message') => {
  const box = $(target);
  if (!box) return;
  box.textContent = text || '';
  box.classList.toggle('is-error', error);
};
function updateKpi(targetId, text) {
  const el = $(targetId);
  if (el) el.textContent = text;
}

function selectTab(tabName) {
  const next = Object.hasOwn(PAGE_META, tabName) ? tabName : 'dashboard';
  state.activeTab = next;
  try { sessionStorage.setItem(TAB_STORE, next); } catch {}
  for (const btn of document.querySelectorAll('[data-tab]')) {
    const active = btn.dataset.tab === next;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-current', active ? 'page' : 'false');
  }
  for (const panel of document.querySelectorAll('[data-panel]')) {
    panel.hidden = panel.dataset.panel !== next;
  }
  const [title, sub] = PAGE_META[next];
  if ($('page-title')) $('page-title').textContent = title;
  if ($('page-subtitle')) $('page-subtitle').textContent = sub;
  $('sidebar')?.classList.remove('open');
  $('menu-toggle')?.setAttribute('aria-expanded', 'false');
}

class ApiError extends Error {
  constructor(message, status = 0, code = 'network', reply = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.notCreated = reply?.not_created === true;
    this.requestId = reply?.request_id;
  }
}

async function api(path, {method = 'GET', body, timeout = 15000} = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const headers = {Accept: 'application/json'};
    if (method !== 'GET') {
      headers['Content-Type'] = 'application/json';
      if (state.csrf) headers['X-CSRF-Token'] = state.csrf;
    }
    const response = await fetch(`/api/admin/${path}`, {
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
      headers,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    });
    let data;
    try { data = await response.json(); }
    catch { throw new ApiError('Server không trả về dữ liệu quản trị hợp lệ.', response.status, 'invalid_response'); }
    if (!response.ok || data.ok !== true) {
      const error = new ApiError(data.error?.message || `Yêu cầu bị từ chối (${response.status}).`, response.status, data.error?.code || 'rejected', data.error);
      if (response.status === 401 && error.code !== 'unlock_failed') {
        state.csrf = '';
        setAuthenticated(false);
        message('Phiên quản trị hết hạn. Mở khóa lại; yêu cầu đang chờ vẫn giữ nguyên.', true, 'unlock-message');
      }
      throw error;
    }
    return data;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(error.name === 'AbortError' ? 'Hết thời gian chờ server.' : 'Không kết nối được tới server.');
  } finally {
    clearTimeout(timer);
  }
}

function setAuthenticated(value) {
  state.authenticated = value;
  state.generation++;
  $('workspace').hidden = !value;
  $('unlock-panel').hidden = value;
  const pill = $('session-status');
  if (pill) {
    pill.className = `badge ${value ? 'badge-good' : 'badge-warn'}`;
    pill.replaceChildren(node('span', null, 'badge-dot'), document.createTextNode(value ? 'Đã mở khóa' : 'Đã khóa'));
  }
  globalThis.bbAdminDashboard?.setAuthenticated(value);
  globalThis.bbAdminAccounts?.setAuthenticated(value);
  globalThis.bbAdminAccessKeys?.setAuthenticated(value);
  if (value) void refreshLogging();
  else { $('logging-toggle').disabled = true; loggingEnabled = null; }
}

let loggingEnabled = null, loggingBusy = false;
async function refreshLogging() {
  const generation = state.generation;
  $('logging-toggle').disabled = true;
  try {
    const result = await api('logging');
    if (generation !== state.generation || !state.authenticated) return;
    loggingEnabled = result.enabled;
    $('logging-status').textContent = result.enabled ? 'Đang ghi log chẩn đoán.' : 'Đã tắt ghi log.';
    $('logging-toggle').textContent = result.enabled ? 'Tắt ghi log' : 'Bật ghi log';
    $('logging-toggle').setAttribute('aria-pressed', String(result.enabled));
  } catch (error) {
    if (generation === state.generation) $('logging-status').textContent = error.message;
  } finally {
    if (generation === state.generation) $('logging-toggle').disabled = !state.authenticated || loggingBusy || loggingEnabled === null;
  }
}

$('logging-toggle').addEventListener('click', async () => {
  if (loggingBusy || !state.authenticated || loggingEnabled === null) return;
  loggingBusy = true;
  $('logging-toggle').disabled = true;
  try { await api('logging', {method: 'POST', body: {enabled: !loggingEnabled}}); }
  catch (error) { $('logging-status').textContent = error.message; }
  finally { loggingBusy = false; if (state.authenticated) await refreshLogging(); }
});

function invalidatePreview() {
  state.preview = null;
  state.bulkPreview = null;
  $('preview-panel').hidden = true;
}

function syncControls() {
  for (const el of document.querySelectorAll('#compose-form input, #compose-form textarea, #cart input, #cart button, .person, #recipient-results input, .catalog-item button, .currency-actions button')) {
    el.disabled = locked();
  }
  if ($('recipient-select-page')) $('recipient-select-page').disabled = locked() || !state.recipientPageRows.length;
  if ($('recipient-clear-selection')) $('recipient-clear-selection').disabled = locked() || !state.recipients.size;
  $('preview-button').disabled = locked() || !state.recipients.size;
  $('preview-button').textContent = state.previewing ? 'Đang kiểm tra…' : 'Kiểm tra trước khi gửi →';
  const canSendSingle = !!state.preview?.can_send && (!state.intent || !!state.preview?.retry);
  const canSendBulk = !!state.bulkPreview?.can_send && !state.intent;
  $('confirm-send').disabled = state.storageFault || state.sending || !(canSendSingle || canSendBulk);
  $('retry-send').disabled = state.storageFault || state.sending;
  $('retry-send').textContent = state.sending ? 'Đang xác nhận…' : 'Kiểm tra / gửi lại cùng mã';
  $('renew-preview').disabled = state.storageFault || state.sending || state.previewing;
  $('cancel-preview').disabled = state.sending || !!state.intent;
  $('logout').disabled = state.sending;
  $('recipient-prev').disabled = state.recipientOffset <= 0;
  $('recipient-next').disabled = state.recipientOffset + 25 >= state.recipientTotal;
  $('catalog-prev').disabled = state.catalogOffset <= 0;
  $('catalog-next').disabled = state.catalogOffset + 40 >= state.catalogTotal;
  globalThis.bbAdminAccounts?.sync();
  globalThis.bbAdminAccessKeys?.sync();
}

function persistIntent() {
  const value = JSON.stringify(state.intent);
  sessionStorage.setItem(STORE, value);
  if (sessionStorage.getItem(STORE) !== value) throw new Error('Storage round-trip failed');
}

function clearIntent() {
  sessionStorage.removeItem(STORE);
  if (sessionStorage.getItem(STORE) !== null) throw new Error('Storage removal failed');
  state.intent = null;
  state.pendingNotice = '';
}

function validIntent(value) {
  const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
  const keys = (x, expected) => object(x) && Object.keys(x).sort().join(',') === [...expected].sort().join(',');
  const text = (x, max, bytes, required = false) => typeof x === 'string' && (!required || x.length > 0) && [...x].length <= max && utf8(x) <= bytes;
  const integer = (x, max) => Number.isSafeInteger(x) && x >= 1 && x <= max;
  if (!keys(value, ['recipient', 'subject', 'body', 'rewards', 'request_id', 'preview_token'])
    || typeof value.request_id !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(value.request_id)
    || !text(value.preview_token, 512, 512, true) || !keys(value.recipient, ['id', 'name'])
    || !integer(value.recipient.id, 0xffffffff) || !text(value.recipient.name, 128, 512, true)
    || !text(value.subject, 80, 240, true) || !text(value.body, 2000, 6000)
    || !Array.isArray(value.rewards) || value.rewards.length > 16) return false;
  const seen = new Set();
  return value.rewards.every(row => {
    if (!keys(row, ['kind', 'id', 'quantity']) || !integer(row.quantity, 0x7fffffff)) return false;
    if (row.kind === 'currency' ? !['cash', 'golden', 'gift'].includes(row.id) : !['combo', 'tank', 'item'].includes(row.kind) || !integer(row.id, 0xffffffff)) return false;
    const key = keyFor(row);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function restoreIntent() {
  try {
    const stored = sessionStorage.getItem(STORE);
    if (stored !== null) {
      const value = JSON.parse(stored);
      if (!validIntent(value)) throw new Error('Invalid pending intent');
      state.intent = value;
    }
  } catch {
    state.storageFault = true;
    message('Không đọc được trạng thái gửi trước đó. Cho phép bộ nhớ trang rồi tải lại.', true);
  }
  renderPending();
}

function renderPending() {
  $('pending-banner').hidden = !state.intent;
  if (state.intent) {
    $('pending-message').textContent = state.pendingNotice || `Thư cho ${state.intent.recipient.name} (ID ${state.intent.recipient.id}). Dùng lại đúng mã này để tránh gửi trùng.`;
    $('pending-key').textContent = state.intent.request_id;
  }
  syncControls();
}

function syncSingleRecipient() {
  state.recipient = state.recipients.size === 1
    ? (() => { const r = [...state.recipients.values()][0]; return {id: r.id, name: r.name}; })()
    : null;
}

function renderRecipientSelection() {
  syncSingleRecipient();
  const selCount = state.recipients.size;
  if ($('recipient-selected-count')) $('recipient-selected-count').textContent = `${selCount} đã chọn`;
  if ($('recipient-clear-selection')) $('recipient-clear-selection').hidden = selCount === 0;
  const allOnPage = state.recipientPageRows.length > 0
    && state.recipientPageRows.every(r => state.recipients.has(r.id));
  if ($('recipient-select-page')) {
    $('recipient-select-page').textContent = allOnPage ? 'Bỏ chọn trang' : 'Chọn trang này';
  }
  const box = $('recipient-selected');
  if (selCount === 0) {
    box.replaceChildren(node('span', 'Chưa chọn người nhận', 'muted'));
  } else if (selCount === 1) {
    const row = [...state.recipients.values()][0];
    box.replaceChildren(
      node('p', 'ĐÃ CHỌN 1 NGƯỜI NHẬN', 'small muted'),
      node('strong', row.name),
      node('span', `ID ${row.id} · ${row.username}`, 'small muted'),
    );
  } else {
    box.replaceChildren(node('p', `ĐÃ CHỌN ${selCount} NGƯỜI NHẬN`, 'small muted'));
    const chips = node('div', null, 'selected-chips');
    for (const [pid, row] of state.recipients) {
      const chip = node('span', null, 'selected-chip');
      chip.append(node('span', `${row.name} (#${pid})`));
      const rm = node('button', '×', 'selected-chip-x');
      rm.type = 'button';
      rm.setAttribute('aria-label', `Bỏ ${row.name}`);
      rm.addEventListener('click', () => toggleRecipientChecked(row, false));
      chip.append(rm);
      chips.append(chip);
    }
    box.append(chips);
  }
  for (const rowEl of $('recipient-results').querySelectorAll('.person-check-row')) {
    const pid = Number(rowEl.dataset.id);
    const checked = state.recipients.has(pid);
    rowEl.classList.toggle('is-checked', checked);
    const cb = rowEl.querySelector('.row-check');
    if (cb) cb.checked = checked;
    const btn = rowEl.querySelector('.person');
    if (btn) btn.setAttribute('aria-pressed', String(checked));
  }
  syncControls();
}

function toggleRecipientChecked(row, checked) {
  if (locked()) return;
  if (checked) {
    if (!state.recipients.has(row.id) && state.recipients.size >= MAX_BULK_RECIPIENTS) {
      message(`Chỉ được chọn tối đa ${MAX_BULK_RECIPIENTS} người nhận mỗi lần gửi.`, true);
      renderRecipientSelection();
      return;
    }
    state.recipients.set(row.id, {id: row.id, name: row.name, username: row.username});
  } else {
    state.recipients.delete(row.id);
  }
  invalidatePreview();
  message('');
  renderRecipientSelection();
}

function selectRecipient(row) {
  if (locked()) return;
  if (state.recipients.size >= 2) {
    toggleRecipientChecked(row, !state.recipients.has(row.id));
    return;
  }
  state.recipients.clear();
  state.recipients.set(row.id, {id: row.id, name: row.name, username: row.username});
  invalidatePreview();
  message('');
  renderRecipientSelection();
}

function selectRecipientPage() {
  if (locked() || !state.recipientPageRows.length) return;
  const allOnPage = state.recipientPageRows.every(r => state.recipients.has(r.id));
  if (allOnPage) {
    for (const r of state.recipientPageRows) state.recipients.delete(r.id);
  } else {
    for (const r of state.recipientPageRows) {
      if (!state.recipients.has(r.id)) {
        if (state.recipients.size >= MAX_BULK_RECIPIENTS) {
          message(`Đã đạt giới hạn tối đa ${MAX_BULK_RECIPIENTS} người nhận.`, true);
          break;
        }
        state.recipients.set(r.id, {id: r.id, name: r.name, username: r.username});
      }
    }
  }
  invalidatePreview();
  renderRecipientSelection();
}

function clearRecipientSelection() {
  if (locked()) return;
  state.recipients.clear();
  invalidatePreview();
  message('');
  renderRecipientSelection();
}

function selectMailRecipients(accountRows) {
  if (locked()) return;
  const valid = [];
  const excluded = [];
  for (const row of accountRows || []) {
    if (row.profile_id !== null && !row.deleted && !row.banned) {
      valid.push({id: row.profile_id, name: row.name || row.username, username: row.username});
    } else {
      excluded.push(row.username);
    }
  }
  if (!valid.length) {
    message('Không có tài khoản nào trong lựa chọn có nhân vật đang hoạt động để gửi thư.', true, 'account-message');
    return;
  }
  state.recipients.clear();
  let truncated = 0;
  for (const rec of valid) {
    if (state.recipients.size >= MAX_BULK_RECIPIENTS) {
      truncated++;
      continue;
    }
    state.recipients.set(rec.id, rec);
  }
  invalidatePreview();
  selectTab('mail');
  renderRecipientSelection();
  const notes = [];
  if (excluded.length) notes.push(`bỏ qua ${excluded.length} tài khoản chưa có nhân vật hoặc đang khóa`);
  if (truncated) notes.push(`giới hạn tối đa ${MAX_BULK_RECIPIENTS} người nhận`);
  message(notes.length
    ? `Đã chọn ${state.recipients.size} người nhận (${notes.join(', ')}).`
    : `Đã chuyển ${state.recipients.size} người nhận từ Quản lý tài khoản sang Tiếp tế qua thư.`);
}

async function loadRecipients(reset = false) {
  if (!state.authenticated) return;
  if (reset) state.recipientOffset = 0;
  const epoch = ++state.recipientEpoch, generation = state.generation, offset = state.recipientOffset;
  $('recipient-results').replaceChildren(node('p', 'Đang tìm nhân vật…', 'empty'));
  try {
    const data = await api(`recipients?${new URLSearchParams({q: $('recipient-query').value.trim(), offset: String(offset), limit: '25'})}`);
    if (epoch !== state.recipientEpoch || generation !== state.generation || !state.authenticated) return;
    state.recipientTotal = data.total;
    state.recipientPageRows = data.rows || [];
    const box = $('recipient-results');
    box.replaceChildren();
    for (const row of state.recipientPageRows) {
      if (state.recipients.has(row.id)) {
        state.recipients.set(row.id, {id: row.id, name: row.name, username: row.username});
      }
      const wrap = node('div', null, 'person-check-row');
      wrap.dataset.id = String(row.id);

      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.className = 'row-check';
      cb.checked = state.recipients.has(row.id);
      cb.setAttribute('aria-label', `Chọn ${row.name}`);
      cb.addEventListener('change', () => toggleRecipientChecked(row, cb.checked));

      const button = node('button', null, 'person');
      button.type = 'button';
      button.dataset.id = row.id;
      button.append(node('strong', row.name), node('span', `ID ${row.id} · ${row.username}`, 'small muted'));
      button.addEventListener('click', () => selectRecipient(row));

      wrap.append(cb, button);
      box.append(wrap);
    }
    if (!state.recipientPageRows.length) box.append(node('p', 'Không có nhân vật phù hợp. Đăng nhập game để tạo nhân vật trước.', 'empty'));
    $('recipient-count').textContent = data.total ? `${offset + 1}–${offset + state.recipientPageRows.length} / ${count(data.total)}` : '0 nhân vật';
    renderRecipientSelection();
  } catch (error) {
    if (epoch === state.recipientEpoch && generation === state.generation) {
      $('recipient-results').replaceChildren(node('p', error.message, 'empty'));
    }
  }
}

const symbols = {currency: 'XU', combo: 'CB', tank: 'TK', crystal: 'TT', material: 'NL', helper: 'TH', avatar: 'AV', background: 'BG', halo: 'VS', skin: 'SK'};

function buildThumb(row, className = 'item-thumb') {
  if (row.icon_url) {
    const img = document.createElement('img');
    img.src = row.icon_url;
    img.alt = '';
    img.className = className;
    img.loading = 'lazy';
    img.addEventListener('error', () => {
      img.replaceWith(node('span', symbols[row.category] || 'ĐỒ', 'item-symbol'));
    });
    return img;
  }
  return node('span', symbols[row.category] || 'ĐỒ', 'item-symbol');
}

function renderCurrencyBar() {
  const bar = $('currency-quick-bar');
  if (!bar) return;
  bar.replaceChildren();
  for (const cid of ['cash', 'gift', 'golden']) {
    const row = state.currencies.get(cid);
    if (!row) continue;
    const card = node('div', null, 'currency-card');
    const head = node('div', null, 'currency-head');
    if (row.icon_url) {
      const img = document.createElement('img');
      img.src = row.icon_url;
      img.alt = '';
      head.append(img);
    }
    head.append(node('strong', row.name));
    const actions = node('div', null, 'currency-actions');
    for (const amount of [10_000, 100_000, 1_000_000]) {
      const btn = node('button', `+${amount >= 1_000_000 ? '1M' : `${amount / 1000}k`}`, 'btn');
      btn.type = 'button';
      btn.addEventListener('click', () => addReward(row, amount));
      actions.append(btn);
    }
    card.append(head, actions);
    bar.append(card);
  }
}

async function ensureCurrencyRows() {
  try {
    const data = await api('catalog?category=currency&offset=0&limit=10');
    state.currencies.clear();
    for (const row of data.rows || []) state.currencies.set(row.id, row);
    renderCurrencyBar();
  } catch {}
}

function renderCategoryPills(categories, selected) {
  const host = $('catalog-cat-pills');
  if (!host) return;
  host.replaceChildren();
  const list = [{id: 'all', label: 'Tất cả'}, ...(categories || []).filter(c => c.id !== 'all')];
  for (const cat of list) {
    const btn = node('button', cat.label, `pill-btn${selected === cat.id ? ' is-active' : ''}`);
    btn.type = 'button';
    btn.dataset.cat = cat.id;
    btn.addEventListener('click', () => {
      $('catalog-category').value = cat.id;
      loadCatalog(true);
    });
    host.append(btn);
  }
}

async function loadCatalog(reset = false) {
  if (!state.authenticated) return;
  if (reset) state.catalogOffset = 0;
  const epoch = ++state.catalogEpoch, generation = state.generation, offset = state.catalogOffset;
  $('catalog-results').replaceChildren(node('p', 'Đang đọc kho vật phẩm…', 'empty'));
  try {
    const currentCat = $('catalog-category').value || 'all';
    const data = await api(`catalog?${new URLSearchParams({q: $('catalog-query').value.trim(), category: currentCat, offset: String(offset), limit: '40'})}`);
    if (epoch !== state.catalogEpoch || generation !== state.generation || !state.authenticated) return;
    state.catalogTotal = data.total;
    const category = $('catalog-category');
    category.replaceChildren(new Option('Tất cả', 'all'));
    for (const row of data.categories || []) if (row.id !== 'all') category.add(new Option(row.label, row.id));
    category.value = [...category.options].some(x => x.value === currentCat) ? currentCat : 'all';
    renderCategoryPills(data.categories, category.value);

    const box = $('catalog-results');
    box.replaceChildren();
    for (const row of data.rows) {
      if (row.kind === 'currency') state.currencies.set(row.id, row);
      const card = node('article', null, 'catalog-item');
      const thumbWrap = node('div', null, 'item-thumb-wrap');
      thumbWrap.append(buildThumb(row, 'item-thumb'));
      const info = node('div', null, 'item-info');
      info.append(
        node('strong', row.name),
        node('p', `${row.kind === 'currency' ? 'Tiền tệ' : row.kind === 'combo' ? row.contents.join(' · ') : `Mã ${row.id}`}${row.unique ? ' · Vĩnh viễn' : ''}${row.level ? ` · LV${row.level}` : ''}`),
      );
      const add = node('button', '+ Thêm', 'btn btn-sm');
      add.type = 'button';
      add.setAttribute('aria-label', `Thêm ${row.name}`);
      add.addEventListener('click', () => addReward(row, 1));
      card.append(thumbWrap, info, add);
      box.append(card);
    }
    if (!data.rows.length) box.append(node('p', 'Không có vật phẩm khớp tìm kiếm.', 'empty'));
    $('catalog-count').textContent = data.total ? `${offset + 1}–${offset + data.rows.length} / ${count(data.total)}` : '0 vật phẩm';
    syncControls();
  } catch (error) {
    if (epoch === state.catalogEpoch && generation === state.generation) {
      $('catalog-results').replaceChildren(node('p', error.message, 'empty'));
    }
  }
}

function addReward(row, amount = 1) {
  if (locked()) return;
  const key = keyFor(row), before = state.cart.get(key);
  if (!before && state.cart.size >= 16) {
    message('Một thư tối đa 16 loại đính kèm.', true);
    return;
  }
  const max = Number(row.max_quantity) || 1;
  const nextQty = Math.min(max, (before ? before.quantity : 0) + amount);
  if (before && before.quantity >= max) {
    message(`${row.name} đã đạt giới hạn ${count(max)} trong một thư.`, true);
    return;
  }
  state.cart.set(key, {...row, quantity: nextQty});
  invalidatePreview();
  renderCart();
  message('');
}

function renderCart() {
  const box = $('cart');
  box.replaceChildren();
  $('cart-count').textContent = `${state.cart.size} / 16`;
  for (const [key, row] of state.cart) {
    const line = node('div', null, 'cart-row');
    line.append(buildThumb(row, 'cart-thumb'));
    const name = node('strong', row.name);
    name.append(node('small', row.kind === 'currency' ? 'Tiền tệ' : row.kind === 'combo' ? row.contents.join(' · ') : `Mã ${row.id}`));
    const input = node('input');
    input.type = 'number'; input.min = '1'; input.max = String(row.max_quantity || 1); input.step = '1';
    input.value = row.quantity; input.inputMode = 'numeric';
    input.setAttribute('aria-label', `Số lượng ${row.name}`);
    input.addEventListener('input', () => {
      if (locked()) return;
      invalidatePreview();
      const value = Number(input.value);
      if (Number.isSafeInteger(value) && value >= 1 && value <= Number(input.max)) {
        row.quantity = value;
        input.setCustomValidity('');
      } else {
        input.setCustomValidity(`Số nguyên từ 1 đến ${count(input.max)}.`);
      }
    });
    const remove = node('button', '×', 'btn btn-sm');
    remove.type = 'button';
    remove.setAttribute('aria-label', `Bỏ ${row.name}`);
    remove.addEventListener('click', () => {
      if (locked()) return;
      state.cart.delete(key);
      invalidatePreview();
      renderCart();
    });
    line.append(name, input, remove);
    box.append(line);
  }
  if (!state.cart.size) box.append(node('p', 'Thư có thể gửi riêng hoặc đính kèm vật phẩm và tiền tệ.', 'empty'));
  syncControls();
}

function payload() {
  for (const input of $('cart').querySelectorAll('input')) if (!input.reportValidity()) throw new Error('Kiểm tra lại số lượng phần quà.');
  const subject = $('subject').value.trim(), body = $('body').value.trim();
  if (!subject || subject.length > 80 || utf8(subject) > 240) throw new Error('Tiêu đề cần 1–80 ký tự.');
  if (body.length > 2000 || utf8(body) > 6000) throw new Error('Lời nhắn tối đa 2000 ký tự.');
  if (!state.recipients.size) throw new Error('Chọn ít nhất một người nhận.');
  const rewards = [...state.cart.values()].map(({kind, id, quantity}) => ({kind, id, quantity}));
  if (state.recipients.size === 1) {
    const rec = [...state.recipients.values()][0];
    return {recipient: {id: rec.id, name: rec.name}, subject, body, rewards};
  }
  return {recipients: [...state.recipients.values()].map(({id, name}) => ({id, name})), subject, body, rewards};
}

async function preview() {
  if (locked() || !state.authenticated) return;
  let draft;
  try { draft = payload(); } catch (error) { message(error.message, true); return; }
  state.previewing = true;
  invalidatePreview();
  $('receipt').hidden = true;
  syncControls();
  message('');
  const generation = state.generation;
  try {
    if (draft.recipients) {
      const result = await api('mail/bulk_preview', {method: 'POST', body: draft});
      if (generation !== state.generation || !state.authenticated) return;
      const canonical = {
        recipients: result.recipients.map(({id, name}) => ({id, name})),
        subject: result.subject,
        body: result.body,
        rewards: result.rewards.map(({kind, id, quantity}) => ({kind, id, quantity})),
      };
      state.bulkPreview = {...result, payload: canonical};
      $('preview-recipient').textContent = `Gửi hàng loạt tới ${result.eligible_count}/${result.total} người nhận hợp lệ`;
      $('preview-subject').textContent = result.subject;
      $('preview-body').textContent = result.body;
      $('preview-rewards').replaceChildren(...result.rewards.map(row => node('li', `${row.name} × ${count(row.quantity)}`)));
      const warnings = [];
      for (const r of result.recipients) {
        if (!r.can_send) {
          const msg = (r.warnings || []).map(w => typeof w === 'string' ? w : w.message || w.code).join('; ') || 'Không đủ điều kiện';
          warnings.push(node('li', `${r.name} (ID ${r.id}): ${msg}`));
        }
      }
      if (result.eligible_count > 0 && result.blocked_count > 0) {
        warnings.unshift(node('li', `${result.eligible_count} người nhận sẽ nhận thư; ${result.blocked_count} người không đủ điều kiện sẽ bị bỏ qua.`));
      }
      $('preview-warnings').replaceChildren(...warnings);
      $('preview-panel').hidden = false;
      $('preview-panel').scrollIntoView({block: 'nearest'});
      if (!result.can_send) message('Không có người nhận nào hợp lệ để gửi.', true);
      return;
    }

    const result = await api('mail/preview', {method: 'POST', body: draft});
    if (generation !== state.generation || !state.authenticated) return;
    const canonical = {recipient: {id: result.recipient.id, name: result.recipient.name}, subject: result.subject, body: result.body, rewards: result.rewards.map(({kind, id, quantity}) => ({kind, id, quantity}))};
    state.preview = {...result, payload: canonical};
    $('preview-recipient').textContent = `Gửi tới ${result.recipient.name} · ID ${result.recipient.id}`;
    $('preview-subject').textContent = result.subject;
    $('preview-body').textContent = result.body;
    $('preview-rewards').replaceChildren(...result.rewards.map(row => node('li', `${row.name} × ${count(row.quantity)}`)));
    $('preview-warnings').replaceChildren(...(result.warnings || []).map(w => node('li', typeof w === 'string' ? w : w.message || w.code || 'Kiểm tra phần quà.')));
    $('preview-panel').hidden = false;
    $('preview-panel').scrollIntoView({block: 'nearest'});
    if (!result.can_send) message('Chưa thể gửi. Xem các điều kiện cần sửa.', true);
  } catch (error) {
    message(error.message, true);
  } finally {
    state.previewing = false;
    syncControls();
  }
}

async function sendMail(retry = false) {
  if (state.storageFault || state.sending || !state.authenticated) return;
  if (!retry && state.bulkPreview && !state.intent) {
    if (!state.bulkPreview.can_send) return;
    state.sending = true;
    syncControls();
    message(`Đang gửi thư tới ${state.bulkPreview.total} người nhận…`);
    try {
      const body = {
        ...state.bulkPreview.payload,
        preview_token: state.bulkPreview.preview_token,
        request_id: id(),
      };
      const result = await api('mail/bulk_send', {method: 'POST', body, timeout: 45000});
      const box = $('receipt');
      const rowsList = node('div', null, 'bulk-results');
      for (const r of result.results || []) {
        const item = node('div', null, `bulk-result-item ${r.status === 'skipped' ? 'is-skipped' : 'is-ok'}`);
        item.append(
          node('strong', `${r.name} (#${r.id})`),
          node('span', r.status === 'sent' ? 'Đã gửi' : r.status === 'duplicate' ? 'Đã gửi trước đó' : (r.message || 'Bỏ qua'), 'small muted'),
        );
        rowsList.append(item);
      }
      box.replaceChildren(
        node('strong', `Đã gửi ${result.sent_count}/${result.total} thư` + (result.skipped_count ? ` (bỏ qua ${result.skipped_count})` : '.')),
        rowsList,
      );
      box.hidden = false;
      invalidatePreview();
      state.cart.clear();
      renderCart();
      $('renew-preview').hidden = true;
      message(`Hoàn tất gửi thư hàng loạt: ${result.sent_count} thành công${result.skipped_count ? `, ${result.skipped_count} bỏ qua` : ''}.`, result.sent_count === 0);
    } catch (error) {
      message(error.message, true);
    } finally {
      state.sending = false;
      syncControls();
    }
    return;
  }

  if (!retry && state.intent && state.preview?.retry && state.preview.can_send) {
    state.intent = {...state.intent, preview_token: state.preview.preview_token};
    retry = true;
  }
  if (!retry) {
    if (!state.preview?.can_send || state.intent) return;
    state.intent = {...state.preview.payload, preview_token: state.preview.preview_token, request_id: id()};
  }
  if (!state.intent) return;
  try { persistIntent(); } catch (error) { state.pendingNotice = error.message; renderPending(); message(error.message, true); return; }
  state.pendingNotice = ''; state.sending = true; renderPending(); syncControls();
  message('Đang xác nhận tạo thư trên server…');
  try {
    const result = await api('mail/send', {method: 'POST', body: state.intent, timeout: 20000});
    if (result.request_id !== state.intent.request_id || !result.mail_id) throw new ApiError('Phản hồi không khớp mã gửi.', 0, 'correlation');
    const box = $('receipt');
    box.replaceChildren(node('strong', result.duplicate ? 'Đã xác nhận thư có sẵn — không gửi trùng.' : 'Đã tạo thư thành công.'),
      node('p', `${result.recipient.name} (ID ${result.recipient.id}) mở Hòm thư trong game để nhận.`), node('code', result.mail_id));
    box.hidden = false;
    clearIntent(); invalidatePreview(); state.cart.clear(); renderCart(); $('renew-preview').hidden = true;
    message('Thư đã được lưu. Đồ sẽ vào túi khi người chơi mở Hòm thư nhận.');
  } catch (error) {
    const proofExpired = ['preview_expired', 'preview_required'].includes(error.code);
    const notCreated = [400, 409].includes(error.status) && error.notCreated && error.requestId === state.intent?.request_id
      && !proofExpired && !['idempotency_conflict', 'admin_required', 'csrf_invalid', 'unlock_failed'].includes(error.code);
    if (notCreated) {
      try {
        clearIntent(); invalidatePreview(); $('renew-preview').hidden = true;
        message(`${error.message} Server xác nhận chưa tạo thư.`, true);
      } catch (storageError) { message(`${error.message} ${storageError.message}`, true); }
    } else {
      $('renew-preview').hidden = !proofExpired;
      message(`${error.message} Giữ nguyên mã yêu cầu đang chờ để kiểm tra lại.`, true);
    }
  } finally {
    state.sending = false;
    renderPending();
    syncControls();
  }
}

async function renewPendingPreview() {
  if (state.storageFault || !state.intent || state.sending || state.previewing || !state.authenticated) return;
  state.previewing = true; syncControls(); const generation = state.generation;
  const {recipient, subject, body, rewards} = state.intent;
  try {
    const result = await api('mail/preview', {method: 'POST', body: {recipient, subject, body, rewards}});
    if (generation !== state.generation || !state.intent) return;
    state.preview = {...result, retry: true};
    $('preview-recipient').textContent = `Xác nhận lại ${result.recipient.name} · ID ${result.recipient.id}`;
    $('preview-subject').textContent = result.subject; $('preview-body').textContent = result.body;
    $('preview-rewards').replaceChildren(...result.rewards.map(row => node('li', `${row.name} × ${count(row.quantity)}`)));
    $('preview-warnings').replaceChildren(...(result.warnings || []).map(w => node('li', typeof w === 'string' ? w : w.message || w.code)));
    $('preview-panel').hidden = false;
  } catch (error) { message(error.message, true); }
  finally { state.previewing = false; syncControls(); }
}

$('menu-toggle')?.addEventListener('click', () => {
  const open = $('sidebar').classList.toggle('open');
  $('menu-toggle').setAttribute('aria-expanded', String(open));
});

$('unlock-form').addEventListener('submit', async event => {
  event.preventDefault();
  const input = $('secret'), secret = input.value.trim();
  input.value = ''; input.type = 'password';
  if ($('unlock-toggle-vis')) { $('unlock-toggle-vis').textContent = 'Hiện'; $('unlock-toggle-vis').setAttribute('aria-pressed', 'false'); }
  $('unlock-submit').disabled = true;
  message('Đang xác thực…', false, 'unlock-message');
  try {
    const result = await api('session', {method: 'POST', body: {secret}});
    if (!result.authenticated || !result.csrf) throw new Error('Server chưa xác nhận phiên quản trị.');
    state.csrf = result.csrf;
    setAuthenticated(true);
    message('', false, 'unlock-message');
    renderPending();
    await Promise.all([ensureCurrencyRows(), loadRecipients(true), loadCatalog(true)]);
  } catch (error) {
    const hint = error.code === 'unlock_failed' && unlockKeyPath
      ? ' Dùng khóa trong tệp được ghi bên dưới.'
      : '';
    message(error.message + hint, true, 'unlock-message');
  } finally {
    $('unlock-submit').disabled = false;
  }
});

async function loadUnlockContext() {
  try {
    const response = await fetch('/health', {cache: 'no-store', signal: AbortSignal.timeout(3000)});
    if (!response.ok) return;
    const health = await response.json();
    if (health.service !== 'bangbang-admin') return;
    const online = health.managed_game === true;
    const mode = online ? 'Máy chủ online · Qua SSH' : 'Game thử trên máy';
    unlockKeyPath = 'data\\admin_buff.key';
    $('unlock-mode').textContent = mode;
    document.title = `Bang Bang Control · ${mode}`;
    $('unlock-key-instructions').textContent = 'Mỗi lần chạy run_admin.bat, hãy mở lại tệp này để lấy khóa mới.';
    $('unlock-key-path').textContent = unlockKeyPath;
    $('unlock-key-path').hidden = false;
  } catch {
    // The generic instructions remain available if the health check is unreachable.
  }
}

$('unlock-toggle-vis')?.addEventListener('click', () => {
  const input = $('secret'), btn = $('unlock-toggle-vis');
  if (!input || !btn) return;
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  btn.textContent = show ? 'Ẩn' : 'Hiện';
  btn.setAttribute('aria-pressed', String(show));
});

for (const btn of document.querySelectorAll('[data-tab]')) {
  btn.addEventListener('click', () => selectTab(btn.dataset.tab));
}
$('logout').addEventListener('click', async () => {
  if (state.sending) return;
  try {
    await api('logout', {method: 'POST', body: {}});
    state.csrf = '';
    invalidatePreview();
    setAuthenticated(false);
    message('Trang đã khóa.', false, 'unlock-message');
  } catch (error) { message(error.message, true); }
});

$('recipient-search').addEventListener('submit', event => { event.preventDefault(); loadRecipients(true); });
$('recipient-select-page')?.addEventListener('click', selectRecipientPage);
$('recipient-clear-selection')?.addEventListener('click', clearRecipientSelection);
$('catalog-search').addEventListener('submit', event => { event.preventDefault(); loadCatalog(true); });
$('catalog-category').addEventListener('change', () => loadCatalog(true));
for (const [prefix, load, size] of [['recipient', loadRecipients, 25], ['catalog', loadCatalog, 40]]) {
  $(prefix + '-prev').addEventListener('click', () => { state[prefix + 'Offset'] = Math.max(0, state[prefix + 'Offset'] - size); load(); });
  $(prefix + '-next').addEventListener('click', () => { state[prefix + 'Offset'] += size; load(); });
}
$('compose-form').addEventListener('submit', event => { event.preventDefault(); preview(); });
for (const input of [$('subject'), $('body')]) input.addEventListener('input', invalidatePreview);
$('cancel-preview').addEventListener('click', () => { if (!state.sending && !state.intent) invalidatePreview(); });
$('confirm-send').addEventListener('click', () => sendMail());
$('retry-send').addEventListener('click', () => sendMail(true));
$('renew-preview').addEventListener('click', renewPendingPreview);

globalThis.bbAdminDashboard?.connect({api, switchTab: selectTab, updateKpi});
globalThis.bbAdminAccounts?.connect({
  api,
  canChange: () => !locked(),
  switchTab: selectTab,
  updateKpi,
  selectMailRecipients,
  onChanged: result => {
    const affectedIds = [];
    if ((result?.operation === 'delete' || result?.operation === 'hard_delete' || result?.operation === 'ban')
        && result.account?.profile_id != null) {
      affectedIds.push(result.account.profile_id);
    } else if (result?.operation === 'bulk_delete' || result?.operation === 'bulk_hard_delete' || result?.operation === 'bulk_ban') {
      for (const row of result.results || []) {
        if (row.status === 'ok' && row.profile_id != null) affectedIds.push(row.profile_id);
      }
    }
    let removed = false;
    for (const pid of affectedIds) {
      if (state.recipients.delete(pid)) removed = true;
    }
    if (removed) {
      invalidatePreview();
      renderRecipientSelection();
    }
    loadRecipients(true);
    globalThis.bbAdminDashboard?.refresh?.();
  },
});
globalThis.bbAdminAccessKeys?.connect({
  api,
  switchTab: selectTab,
  updateKpi,
  onChanged: () => globalThis.bbAdminDashboard?.refresh?.(),
});

{
  let initialTab = 'dashboard';
  try { initialTab = sessionStorage.getItem(TAB_STORE) || 'dashboard'; } catch {}
  if (location.hash === '#access-keys-panel') initialTab = 'keys';
  else if (location.hash === '#account-panel') initialTab = 'accounts';
  else if (location.hash === '#mail-panel') initialTab = 'mail';
  else if (location.hash === '#winrates-panel') initialTab = 'winrates';
  else if (location.hash === '#system-panel') initialTab = 'system';
  selectTab(initialTab);
}
restoreIntent();
void loadUnlockContext();
try {
  const result = await api('session');
  if (!result.enabled) {
    $('unlock-form').hidden = true;
    message('Web Admin chưa được bật.', false, 'unlock-message');
  } else if (result.authenticated && result.csrf) {
    state.csrf = result.csrf;
    setAuthenticated(true);
    await Promise.all([ensureCurrencyRows(), loadRecipients(), loadCatalog()]);
  } else {
    setAuthenticated(false);
  }
} catch (error) {
  setAuthenticated(false);
  message(error.message, true, 'unlock-message');
}
