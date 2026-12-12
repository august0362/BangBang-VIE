import {renderLineChart} from './chart.js?v=m13-sc1';

const $ = id => document.getElementById(id);
const SVG_NS = 'http://www.w3.org/2000/svg';
const fmtInt = n => Number(n || 0).toLocaleString('vi-VN');
const el = (tag, text, className) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = String(text);
  if (className) n.className = className;
  return n;
};

let core = null;
const state = {
  authenticated: false,
  windowSeconds: 3600,
  overview: null,
  playerData: null,
  pendingPower: null,
  busy: false,
  timer: 0,
};

function fmtUptime(seconds) {
  if (seconds == null) return '—';
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h ? `${h}h ${m}m` : m ? `${m}m ${r}s` : `${r}s`;
}

function setBadge(targetId, tone, label) {
  const node = $(targetId);
  if (!node) return;
  node.className = `badge badge-${tone}`;
  node.replaceChildren(el('span', null, 'badge-dot'), document.createTextNode(label));
}

function stateBadgeView(serverState) {
  if (serverState === 'online') return ['good', 'Đang chạy'];
  if (serverState === 'maintenance') return ['warn', 'Bảo trì (Server OFF)'];
  return ['crit', 'Đã tắt (Offline)'];
}

function renderOverview(data) {
  state.overview = data;
  const srv = data.server || {};
  const accts = data.accounts || {};
  const keys = data.access_keys || {};
  const matches = data.matches || {};
  const [tone, label] = stateBadgeView(srv.state);

  setBadge('sidebar-server-badge', tone, label);
  setBadge('head-server-badge', tone, label);
  setBadge('dash-power-badge', tone, label);

  if ($('profile-badge')) {
    $('profile-badge').textContent = ['vie', 'online'].includes(srv.profile?.mode) ? 'VIE' : 'TEST';
  }
  const gameLink = $('topbar-game-link');
  if (gameLink) {
    gameLink.href = srv.game_url || '/html5/';
    gameLink.hidden = !srv.reachable;
  }

  $('sidebar-online').textContent = fmtInt(srv.online_count);
  $('sidebar-uptime').textContent = fmtUptime(srv.uptime_s);
  $('sidebar-key-mode').textContent = srv.require_access_key ? 'Online Key 1:1' : 'Local';

  $('kpi-server-state').textContent = label;
  $('kpi-server-detail').textContent = srv.reachable
    ? `${srv.url} · PID ${srv.pid || '?'}`
    : 'Tiến trình Game Server đang tắt';
  $('kpi-online').textContent = fmtInt(srv.online_count);
  $('kpi-online-detail').textContent = srv.online_usernames?.length
    ? srv.online_usernames.slice(0, 4).join(', ')
    : `${fmtInt(srv.in_battle_count)} đang trong trận`;
  $('kpi-accounts').textContent = `${fmtInt(accts.active)} / ${fmtInt(accts.all)}`;
  $('kpi-accounts-detail').textContent = `${fmtInt(accts.banned)} bị Ban · ${fmtInt(accts.deleted)} xóa mềm`;
  $('kpi-keys').textContent = `${fmtInt(keys.total)} key · ${fmtInt(matches.total)} trận`;
  $('kpi-mode').textContent = `${fmtInt(keys.bound)} đã gắn · ${fmtInt(keys.unused)} chưa dùng`;

  const maintEnabled = !!srv.maintenance?.enabled;
  $('srv-start-btn').disabled = state.busy || !!srv.reachable;
  $('srv-stop-btn').disabled = state.busy || !srv.reachable;
  $('srv-restart-btn').disabled = state.busy || !srv.reachable;
  $('srv-maint-btn').disabled = state.busy;
  $('srv-maint-btn').textContent = maintEnabled ? 'Mở lại Server (Tắt bảo trì)' : 'Chuyển chế độ Server OFF';

  setBadge('sys-maint-badge', maintEnabled ? 'warn' : 'good', maintEnabled ? 'Đang bảo trì (OFF)' : 'Đang mở cửa');
  if ($('maint-message') && document.activeElement !== $('maint-message')) {
    $('maint-message').value = srv.maintenance?.message || '';
  }
  if ($('maint-allow-admin')) $('maint-allow-admin').checked = srv.maintenance?.allow_admin !== false;

  $('sys-profile').textContent = `${srv.profile?.name || 'Bang Bang'} (${srv.profile?.mode || 'test'})`;
  $('sys-game-url').textContent = srv.game_url || 'Đang tắt';
  $('sys-pid-uptime').textContent = srv.reachable ? `PID ${srv.pid} · ${fmtUptime(srv.uptime_s)}` : 'Offline';
  $('sys-key-mode').textContent = srv.require_access_key ? 'Bắt buộc Access Key 1:1' : 'Tự do (chưa bật key)';
  const db = srv.database || {};
  const assets = srv.assets || {};
  const value = (n, unit = '') => n == null ? '—' : `${n}${unit}`;
  $('sys-db-path').textContent = db.backend === 'postgresql'
    ? (db.status === 'online' ? `PostgreSQL · ${(db.storage_bytes / 1048576).toFixed(1)} MiB · ${db.connections} kết nối · pool ${db.pool_size - db.pool_available}/${db.pool_max} · ${db.requests_waiting} chờ` : 'PostgreSQL mất kết nối')
    : (srv.db_path || '—');
  $('sys-compute').textContent = `${value(srv.cpu_percent, '%')} / ${value(srv.ram_mib, ' MiB')}`;
  $('sys-game-load').textContent = `${value(srv.active_rooms)} phòng / ${value(srv.active_battles)} trận / ${value(srv.tps)} TPS`;
  $('sys-latency').textContent = `Trạng thái ${value(srv.status_latency_ms, ' ms')} · Đăng nhập p95 ${value(srv.login_p95_ms, ' ms')}`;
  $('sys-assets').textContent = Object.entries(assets).filter(([, value]) => ['number', 'string'].includes(typeof value))
    .slice(0, 10).map(([key, value]) => `${key} ${value}`).join(' · ') || '—';
  $('sys-monitoring').textContent = srv.reachable ? 'Đã kết nối' : 'Game offline';
}

function renderPlayerChart(data) {
  state.playerData = data;
  const host = $('player-chart-host');
  if (!host) return;
  const samples = data.samples || [];
  $('player-chart-meta').textContent = `Hiện tại: ${fmtInt(data.current)} · Đỉnh: ${fmtInt(data.peak)} · Trung bình: ${data.average} · ${fmtInt(data.sample_count)} mẫu`;

  renderLineChart(host, {
    label: 'Biểu đồ số lượng người chơi',
    times: samples.map(s => s.ts_ms),
    series: [
      {label: 'Người chơi online', stroke: '#c8742c', swatchClass: 'swatch-s1', values: samples.map(s => s.online)},
      {label: 'Trong trận', stroke: '#199e70', swatchClass: 'swatch-s2', values: samples.map(s => s.in_battle)},
    ],
    windowMs: Number(data.window_seconds || state.windowSeconds) * 1000,
    maxGapMs: Math.max(120_000, Number(data.window_seconds || 3600) * 150),
    format: v => `${Math.round(v)}`,
    minTop: 4,
    height: 220,
  });
}

function balanceBadge(tag) {
  if (tag === 'strong') return el('span', 'Mạnh (>=56%)', 'badge badge-warn');
  if (tag === 'weak') return el('span', 'Yếu (<=44%)', 'badge badge-crit');
  if (tag === 'sample') return el('span', 'Ít mẫu (<5 trận)', 'badge');
  return el('span', 'Cân bằng', 'badge badge-good');
}

function makeTankThumb(iconUrl) {
  if (!iconUrl) return el('span', 'TK', 'item-symbol');
  const img = document.createElement('img');
  img.src = iconUrl;
  img.alt = '';
  img.className = 'tank-thumb';
  img.loading = 'lazy';
  return img;
}

function makeWinrateSvg(winRate) {
  const pct = Math.max(0, Math.min(100, Number(winRate || 0)));
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', 'wr-svg');
  svg.setAttribute('viewBox', '0 0 100 8');
  const bg = document.createElementNS(SVG_NS, 'rect');
  bg.setAttribute('x', '0'); bg.setAttribute('y', '0'); bg.setAttribute('width', '100'); bg.setAttribute('height', '8'); bg.setAttribute('rx', '4');
  bg.setAttribute('fill', '#241b16');
  const fill = document.createElementNS(SVG_NS, 'rect');
  fill.setAttribute('x', '0'); fill.setAttribute('y', '0'); fill.setAttribute('width', String(pct)); fill.setAttribute('height', '8'); fill.setAttribute('rx', '4');
  fill.setAttribute('fill', pct >= 56 ? '#fab219' : pct <= 44 ? '#d03b3b' : '#199e70');
  svg.append(bg, fill);
  return svg;
}

function renderWinrates(data) {
  const rows = data.rows || [];
  if ($('wr-summary-badge')) {
    $('wr-summary-badge').textContent = `${fmtInt(data.total_matches)} trận · ${fmtInt(data.total_picks)} lượt chọn`;
  }

  const dashBox = $('dash-winrates-list');
  if (dashBox) {
    dashBox.replaceChildren();
    if (!rows.length) {
      dashBox.append(el('p', 'Chưa có trận nào được ghi nhận. Hoàn tất trận PK để xem tỉ lệ thắng.', 'empty'));
    } else {
      for (const r of rows.slice(0, 6)) {
        const row = el('div', null, 'access-key-row');
        const left = el('div', null, 'tank-cell');
        left.append(makeTankThumb(r.icon_url));
        const info = el('div');
        info.append(el('strong', r.tank_name), el('p', `${fmtInt(r.games)} trận · ${r.wins}W / ${r.losses}L`, 'small muted'));
        left.append(info);
        const right = el('div', null, 'wr-cell');
        right.append(el('strong', `${r.win_rate}%`, 'mono'), makeWinrateSvg(r.win_rate));
        row.append(left, right);
        dashBox.append(row);
      }
    }
  }

  const tbody = $('wr-tbody');
  if (tbody) {
    tbody.replaceChildren();
    $('wr-empty').hidden = rows.length > 0;
    for (const r of rows) {
      const tr = el('tr');
      const tdTank = el('td');
      const cell = el('div', null, 'tank-cell');
      cell.append(makeTankThumb(r.icon_url), el('div', null));
      cell.lastChild.append(el('strong', r.tank_name), el('div', `#${r.tank_id}`, 'small muted mono'));
      tdTank.append(cell);

      const tdGames = el('td', fmtInt(r.games), 'mono');
      const tdRecord = el('td', `${r.wins} / ${r.losses} / ${r.draws}`, 'mono');
      const tdWr = el('td');
      const wrBox = el('div', null, 'wr-cell');
      wrBox.append(makeWinrateSvg(r.win_rate), el('strong', `${r.win_rate}%`, 'mono'));
      tdWr.append(wrBox);
      const tdPick = el('td', `${r.pick_rate}%`, 'mono');
      const tdKda = el('td', `${r.avg_kills} / ${r.avg_deaths} / ${r.avg_assists}`, 'mono');
      const tdTag = el('td');
      tdTag.append(balanceBadge(r.balance_tag));
      tr.append(tdTank, tdGames, tdRecord, tdWr, tdPick, tdKda, tdTag);
      tbody.append(tr);
    }
  }
}

async function refreshAll(includeCharts = true) {
  if (!state.authenticated || !core || state.polling) return;
  state.polling = true;
  try {
    const overview = await core.api('overview');
    if (!state.authenticated) return;
    renderOverview(overview);
    if (!includeCharts || !overview.server?.reachable || overview.server?.database?.status === 'offline') return;
    const [players, winrates] = await Promise.allSettled([
      core.api(`analytics/players?window=${state.windowSeconds}`),
      loadWinratesData(),
    ]);
    if (!state.authenticated) return;
    if (players.status === 'fulfilled') renderPlayerChart(players.value);
    if (winrates.status === 'fulfilled') renderWinrates(winrates.value);
  } catch (error) {
    $('sys-monitoring').textContent = error.message || 'Mất kết nối quản trị';
    setBadge('sidebar-server-badge', 'warn', 'Mất kết nối');
    setBadge('head-server-badge', 'warn', 'Mất kết nối');
  } finally {
    state.polling = false;
  }
}

async function loadWinratesData() {
  const params = new URLSearchParams({
    days: $('wr-days')?.value || '0',
    ranked_only: $('wr-ranked')?.value || '0',
    include_bots: $('wr-bots')?.value || '0',
    q: $('wr-query')?.value.trim() || '',
  });
  return core.api(`analytics/winrates?${params}`);
}

async function loadWinrates() {
  if (!state.authenticated || !core) return;
  try {
    const data = await loadWinratesData();
    renderWinrates(data);
  } catch {}
}

function askPower(action) {
  const maintEnabled = !!state.overview?.server?.maintenance?.enabled;
  const labels = {
    start: 'Khởi động Game Server?',
    stop: 'Tắt hẳn Game Server? Mọi người chơi sẽ bị ngắt kết nối ngay lập tức.',
    restart: 'Khởi động lại Game Server? Kết nối hiện tại sẽ tạm gián đoạn vài giây.',
    maint: maintEnabled
      ? 'Mở lại Server cho tất cả người chơi đăng nhập?'
      : 'Chuyển Game Server sang chế độ Bảo trì (Server OFF)? Người chơi sẽ thấy thông báo bảo trì và không thể vào trận.',
  };
  state.pendingPower = action;
  $('dash-power-confirm-text').textContent = labels[action] || '';
  $('dash-power-confirm').hidden = false;
}

async function runPowerAction(action) {
  if (!state.authenticated || !core || state.busy) return;
  state.busy = true;
  $('dash-power-confirm').hidden = true;
  $('dash-power-notice').classList.remove('is-error');
  $('dash-power-notice').textContent = 'Đang thực thi lệnh điều khiển server…';
  try {
    let reply;
    if (['start', 'stop', 'restart'].includes(action)) {
      reply = await core.api(`server/${action}`, {method: 'POST', body: {}, timeout: 70000});
    } else if (action === 'maint') {
      const next = !state.overview?.server?.maintenance?.enabled;
      reply = await core.api('server/maintenance', {
        method: 'POST',
        timeout: 70000,
        body: {
          enabled: next,
          message: $('maint-message')?.value.trim() || '',
          allow_admin: $('maint-allow-admin')?.checked !== false,
          kick_active: $('maint-kick-active')?.checked !== false,
        },
      });
    }
    if (reply?.server) {
      renderOverview({...state.overview, server: reply.server});
    }
    $('dash-power-notice').textContent = 'Đã cập nhật trạng thái Game Server.';
    await refreshAll();
  } catch (error) {
    $('dash-power-notice').classList.add('is-error');
    $('dash-power-notice').textContent = error.message;
  } finally {
    state.busy = false;
    state.pendingPower = null;
  }
}

async function applyMaintenance(enabled) {
  if (!state.authenticated || !core || state.busy) return;
  state.busy = true;
  $('maint-notice').classList.remove('is-error');
  $('maint-notice').textContent = 'Đang cập nhật chế độ bảo trì…';
  try {
    const reply = await core.api('server/maintenance', {
      method: 'POST',
      timeout: 70000,
      body: {
        enabled: !!enabled,
        message: $('maint-message').value.trim(),
        allow_admin: $('maint-allow-admin').checked,
        kick_active: $('maint-kick-active').checked,
      },
    });
    if (reply?.server) renderOverview({...state.overview, server: reply.server});
    $('maint-notice').textContent = enabled
      ? 'Đã chuyển server sang chế độ Bảo trì (Server OFF).'
      : 'Đã mở lại server cho người chơi.';
  } catch (error) {
    $('maint-notice').classList.add('is-error');
    $('maint-notice').textContent = error.message;
  } finally {
    state.busy = false;
  }
}

function setAuthenticated(value) {
  state.authenticated = value;
  clearInterval(state.timer);
  state.timer = 0;
  if (value) {
    void refreshAll();
    state.timer = setInterval(() => {
      if (!document.hidden && state.authenticated && !state.busy) void refreshAll(false);
    }, 10_000);
  }
}

function connect(value) {
  core = value;
}

$('refresh-overview')?.addEventListener('click', () => refreshAll());
$('goto-winrates')?.addEventListener('click', () => core?.switchTab?.('winrates'));
$('chart-windows')?.addEventListener('click', event => {
  const btn = event.target.closest('[data-window]');
  if (!btn) return;
  state.windowSeconds = Number(btn.dataset.window || 3600);
  for (const elBtn of document.querySelectorAll('#chart-windows [data-window]')) {
    elBtn.classList.toggle('is-active', elBtn === btn);
  }
  void refreshAll();
});

$('srv-start-btn')?.addEventListener('click', () => askPower('start'));
$('srv-stop-btn')?.addEventListener('click', () => askPower('stop'));
$('srv-restart-btn')?.addEventListener('click', () => askPower('restart'));
$('srv-maint-btn')?.addEventListener('click', () => askPower('maint'));
$('dash-power-yes')?.addEventListener('click', () => { if (state.pendingPower) void runPowerAction(state.pendingPower); });
$('dash-power-no')?.addEventListener('click', () => { state.pendingPower = null; $('dash-power-confirm').hidden = true; });
$('maint-enable-btn')?.addEventListener('click', () => void applyMaintenance(true));
$('maint-disable-btn')?.addEventListener('click', () => void applyMaintenance(false));
$('wr-refresh')?.addEventListener('click', () => void loadWinrates());
$('wr-query')?.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); void loadWinrates(); } });
for (const sel of [$('wr-days'), $('wr-ranked'), $('wr-bots')]) {
  sel?.addEventListener('change', () => void loadWinrates());
}

globalThis.bbAdminDashboard = {connect, setAuthenticated, refresh: refreshAll};
