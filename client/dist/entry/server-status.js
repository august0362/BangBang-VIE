import './showcase.js?v=1';

const GAME_URL = new URL('../', import.meta.url);
const STATUS_URL = new URL('../../api/auth_config', import.meta.url);
const BUILD = document.querySelector('meta[name="bb-runtime-build"]')?.content ?? 'offline';
const UPDATE_KEY = 'vie-client-update';
STATUS_URL.searchParams.set('build', BUILD);
const shell = document.getElementById('m8-shell');
const standalone = document.getElementById('vie-offline');
const title = document.title;
let screen;
let request;
let timer;
let misses = 0;
let updating = false;

function showOffline(message) {
  if (!screen) {
    screen = standalone ?? document.createElement('main');
    screen.className = 'vie-offline-screen';
    screen.setAttribute('aria-labelledby', 'vie-offline-title');
    screen.innerHTML = `
      <div class="vie-offline-frame">
        <header class="vie-offline-header">
          <div class="vie-offline-brand">Bang Bang <span>VIE</span></div>
          <span class="vie-offline-status" role="status"><i></i><span>Server đã tắt</span></span>
        </header>
        <div class="vie-offline-content">
          <div class="vie-offline-copy">
            <h1 id="vie-offline-title" tabindex="-1">Triển lãm<br> tank</h1>
            <p data-outage></p>
            <p class="vie-offline-return">Trang sẽ tự quay lại game khi server hoạt động lại.</p>
          </div>
          <vie-tank-showcase></vie-tank-showcase>
        </div>
      </div>`;
    if (!standalone) {
      document.body.append(screen);
      shell.inert = true;
      document.querySelector('.shell').inert = true;
      document.body.classList.add('vie-game-offline');
      screen.querySelector('h1').focus();
    }
    document.title = 'Triển lãm tank | Bang Bang VIE';
  }
  const status = screen.querySelector('.vie-offline-status span');
  const description = screen.querySelector('[data-outage]');
  const label = message !== null ? 'Server đang bảo trì' : 'Server đã tắt';
  if (status.textContent !== label) status.textContent = label;
  const detail = message || 'Sảnh đang đóng. Trong lúc chờ, bạn có thể xem tank và thử các skin trong triển lãm.';
  if (description.textContent !== detail) description.textContent = detail;
}

// The server refuses this page after a deployment, so leave the match and reload.
function showUpdate(build) {
  updating = true;
  const failed = sessionStorage.getItem(UPDATE_KEY) === build;
  const panel = document.createElement('main');
  panel.className = 'vie-update-screen';
  panel.setAttribute('role', 'alertdialog');
  panel.setAttribute('aria-labelledby', 'vie-update-title');
  panel.innerHTML = `
    <section>
      <h1 id="vie-update-title">Đã có bản mới</h1>
      <p></p>
      <button type="button">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 5-5m-5 5-5-5M4 20h16"/></svg>
        <span>Tải bản mới</span>
      </button>
    </section>`;
  panel.querySelector('p').textContent = failed
    ? 'Chưa tải được bản mới. Hãy bấm nút bên dưới để thử lại.'
    : 'Game đang tự cập nhật rồi đưa bạn vào lại sảnh. Trận đang chơi dở đã hủy, không cộng hay trừ điểm.';
  const button = panel.querySelector('button');
  button.addEventListener('click', () => {
    button.disabled = true;
    location.reload();
  });
  screen?.remove();
  document.body.append(panel);
  shell.inert = true;
  document.querySelector('.shell').inert = true;
  document.body.classList.add('vie-game-offline');
  button.focus();
  if (failed) return;
  // One automatic try per build, so a stale cache can never cause a reload loop.
  sessionStorage.setItem(UPDATE_KEY, build);
  setTimeout(() => location.reload(), 2500);
}

function restoreGame() {
  if (standalone) {
    GAME_URL.search = location.search;
    location.replace(GAME_URL);
    return;
  }
  screen.remove();
  screen = undefined;
  shell.inert = false;
  document.querySelector('.shell').inert = false;
  document.body.classList.remove('vie-game-offline');
  document.title = title;
}

async function probe() {
  try {
    const response = await fetch(STATUS_URL, { cache: 'no-store', signal: AbortSignal.timeout(3800) });
    if ([502, 503, 504].includes(response.status)) return { unavailable: true };
    if (!response.ok) return null;
    const state = await response.json();
    return typeof state.maintenance === 'boolean' ? state : null;
  } catch {
    return null;
  }
}

async function update() {
  if (request || updating) return;
  clearTimeout(timer);
  request = probe();
  const state = await request;
  request = undefined;
  if (state?.unavailable) {
    if (++misses >= 2 || standalone) showOffline(null);
  } else if (!state) {
    // A busy connection may delay this check while assets are downloading.
    const stage = shell?.dataset.screen;
    if (standalone || (!screen && !shell?.dataset.assetLoading && (!stage || stage === 'boot' || stage === 'login'))) {
      if (++misses >= 2 || standalone) showOffline(null);
    } else {
      misses = 0;
    }
  } else {
    misses = 0;
    if (!standalone && state.clientBuild && state.clientBuild !== BUILD) return showUpdate(state.clientBuild);
    if (!standalone) sessionStorage.removeItem(UPDATE_KEY);
    if (state.maintenance) showOffline(state.maintenanceMessage || 'Server đang bảo trì. Bạn có thể xem tank và thử skin trong lúc chờ.');
    else if (screen) {
      restoreGame();
      if (standalone) return;
    }
  }
  timer = setTimeout(update, screen ? 4500 : 7000);
}

if (standalone) showOffline(null);
window.addEventListener('online', update);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) update();
});
update();
