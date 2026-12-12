import './showcase.js?v=1';

const GAME_URL = new URL('../', import.meta.url);
const STATUS_URL = new URL('../../api/auth_config', import.meta.url);
const shell = document.getElementById('m8-shell');
const standalone = document.getElementById('vie-offline');
const title = document.title;
let screen;
let request;
let timer;
let misses = 0;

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
  if (request) return;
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
