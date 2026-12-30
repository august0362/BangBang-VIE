const GAME_URL = new URL('../', import.meta.url);
const STATUS_URL = new URL('../../api/auth_config', import.meta.url);
const BUILD = document.querySelector('meta[name="bb-runtime-build"]')?.content ?? 'offline';
const UPDATE_KEY = 'vie-client-update';
STATUS_URL.searchParams.set('build', BUILD);
const shell = document.getElementById('m8-shell');
const standalone = document.getElementById('vie-offline');
const title = document.title;
let screen;
let stopScene;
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
      <canvas aria-hidden="true"></canvas>
      <div class="vie-scene-shade"></div><div class="vie-scene-grain"></div>
      <div class="vie-offline-status" role="status">
        <div class="vie-offline-mark" aria-hidden="true">
          <div class="vie-offline-ring"><i></i><i></i><i></i><i></i><i></i></div>
          <b>z</b><b>z</b><b>z</b>
        </div>
        <div>
          <h1 id="vie-offline-title" tabindex="-1"></h1>
          <p></p>
        </div>
      </div>
      <button class="vie-scene-motion hide" type="button">Chạm để lia theo máy</button>
      <div class="vie-scene-themes" aria-label="Đổi bảng màu"><span></span><div></div></div>`;
    if (!standalone) {
      document.body.append(screen);
      shell.inert = true;
      document.querySelector('.shell').inert = true;
      document.body.classList.add('vie-game-offline');
      screen.querySelector('h1').focus();
    }
    // The text still shows on a plain background if the scene cannot be loaded.
    const root = screen;
    import('./offline-scene.js?v=1').then(({ mountScene }) => {
      if (root === screen) stopScene = mountScene(root);
    }).catch(error => console.warn('Không mở được cảnh bảo trì', error));
  }
  const label = message !== null ? 'Server đang bảo trì' : 'Server đã tắt';
  setText('h1', label);
  setText('p', message || 'Trang sẽ tự vào lại game khi server mở.');
  document.title = `${label} | Bang Bang VIE`;
}

function setText(selector, text) {
  const node = screen.querySelector(selector);
  if (node.textContent !== text) node.textContent = text;
}

// Five dots light up one per second, then the server is checked again.
function restartRing() {
  const ring = screen.querySelector('.vie-offline-ring');
  ring.replaceWith(ring.cloneNode(true));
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
  stopScene?.();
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
  stopScene?.();
  stopScene = undefined;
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
    if (state.maintenance) showOffline(state.maintenanceMessage || '');
    else if (screen) {
      updating = true;
      screen.classList.add('open');
      setText('h1', 'Server đã mở');
      setText('p', 'Đang vào lại game.');
      await new Promise(done => setTimeout(done, 900));
      restoreGame();
      if (standalone) return;
      updating = false;
    }
  }
  if (screen) restartRing();
  timer = setTimeout(update, screen ? 5000 : 7000);
}

if (standalone) showOffline(null);
window.addEventListener('online', update);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) update();
});
update();
