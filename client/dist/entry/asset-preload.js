const ENTRY_IMAGES = [
  'lobby.background', 'lobby.platform', 'lobby.tankNameBackground', 'lobby.switchTank',
  'lobby.pvp', 'lobby.pve', 'lobby.league', 'lobby.guildWarDisabled',
  'lobby.shop', 'lobby.rank', 'lobby.guild', 'lobby.shopCover',
  'currency.background', 'currency.plus', 'currency.payment', 'currency.money',
  'currency.coupon', 'currency.gold', 'currency.diamond',
  'navigation.backgroundLarge', 'navigation.backgroundXL', 'navigation.background',
  'navigation.shop', 'navigation.shopLabel', 'navigation.militaryRank', 'navigation.crystal',
  'navigation.blue', 'navigation.tankLabel', 'navigation.bagLabel',
  'chrome.friend', 'chrome.helper', 'chrome.settingBackground', 'chrome.socialIcon',
  'chrome.questIcon', 'chrome.bar_01', 'chrome.bar_02', 'chrome.bar_03',
  'public.returnBackground', 'public.returnSmall', 'public.return', 'public.settings',
  'public.settingsIcon', 'zh_CN/gui_summer/controls/main/worldBoss.png',
  'loading.background', 'loading.shadow', 'loading.versus', 'loading.hexagon',
  'loading.selfHexagon', 'loading.progress', 'loading.progressTrack', 'loading.map19Mini',
  'flow.chatbghead', 'flow.chatbgmid', 'flow.chatbgtail', 'flow.chat_enter',
];

const ESSENTIAL_IMAGES = [
  'lobby.background', 'lobby.platform', 'loading.background', 'loading.shadow', 'loading.versus',
];

const ENTRY_BATCH_TIMEOUT_MS = 25000;
const ENTRY_IMAGE_TIMEOUT_MS = 12000;

function withTimeout(promise, ms, message) {
  let timer;
  const guard = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), ms);
  });
  return Promise.race([promise, guard]).finally(() => clearTimeout(timer));
}

export function entryAssetDiagnostics() {
  try {
    return globalThis.__bbAssetDiagnostics ? globalThis.__bbAssetDiagnostics() : { failures: [], count: 0 };
  } catch {
    return { failures: [], count: 0 };
  }
}

function portraitImages(assets, tank) {
  if (!tank) return [];
  const portrait = assets.portraitForTank(tank, { size: 200, animate: false });
  const urls = Array.from(portrait.querySelectorAll('img[src]'), image => image.src);
  for (const layer of portrait.querySelectorAll('[style]')) {
    const match = /^url\("(.+)"\)$/.exec(layer.style.backgroundImage);
    if (match) urls.push(match[1]);
  }
  portrait.dispose?.();
  return urls.map(url => ({ url }));
}

export async function loadEntryAssets(ui, getTank, warmBattleCatalog = () => {}) {
  const panel = document.getElementById('loading');
  const message = panel.querySelector('[role="status"]');
  const progress = panel.querySelector('progress');
  const count = panel.querySelector('output');
  const retry = panel.querySelector('a');
  const setPercent = percent => {
    progress.value = percent;
    count.textContent = percent + '%';
  };
  panel.hidden = false;
  panel.classList.add('is-active');
  if (location.hash === '#loading') history.replaceState(history.state, '', location.pathname + location.search);
  ui.host.dataset.assetLoading = 'true';
  ui.host.inert = true;
  retry.hidden = true;
  setPercent(0);
  message.textContent = 'Đang đọc danh mục tài nguyên…';
  const close = () => {
    panel.hidden = true;
    panel.classList.remove('is-active');
    delete ui.host.dataset.assetLoading;
    ui.host.inert = false;
  };

  try {
    await withTimeout(ui.assets.load(), 30000, 'Không tải được danh mục tài nguyên.');
    const tank = getTank();
    const candidates = [
      ...ENTRY_IMAGES.map(key => ui.assets.get(key)),
      ui.assets.get(`chrome.tankLevel${Math.min(11, tank?.level || 1)}`),
      ...portraitImages(ui.assets, tank),
    ];
    const images = new Map();
    for (const image of candidates) {
      const url = image?.stillUrl || image?.url;
      if (/\.(?:png|jpe?g|webp)(?:$|[?#])/i.test(url || '')) images.set(url, image);
    }
    const essentials = new Set(ESSENTIAL_IMAGES.map(key => {
      const asset = ui.assets.get(key);
      return asset?.stillUrl || asset?.url;
    }));
    if (essentials.has(undefined)) throw new Error('Thiếu ảnh nền hoặc ảnh màn vào trận.');

    // Milestones: web session and catalog, decoded entry images, then the live lobby.
    message.textContent = 'Đang tải hình ảnh sảnh và xe tăng…';
    setPercent(10);
    let completed = 0;
    const downloads = Array.from(images, async ([url, image]) => {
      let decoded = null;
      try {
        [decoded] = await withTimeout(
          ui.assets.preloadImages([image], { timeoutMs: ENTRY_IMAGE_TIMEOUT_MS }),
          ENTRY_IMAGE_TIMEOUT_MS + 2000,
          'Hết thời gian tải ảnh.',
        );
      } catch {
        decoded = null;
      }
      setPercent(10 + Math.floor(85 * ++completed / images.size));
      return { url, decoded, essential: essentials.has(url) };
    });
    warmBattleCatalog();
    const results = await withTimeout(
      Promise.all(downloads),
      ENTRY_BATCH_TIMEOUT_MS,
      'Hết thời gian tải ảnh vào game.',
    );
    const failedEssential = results.filter(result => !result.decoded && result.essential);
    if (failedEssential.length) {
      const diag = entryAssetDiagnostics();
      ui.host.dataset.assetFailures = String(diag.count || failedEssential.length);
      throw new Error('Không tải được ảnh chính của game. Hãy tải lại.');
    }
    ui.host.dataset.assetFailures = '0';
    message.textContent = 'Đang kết nối sảnh…';
    // loadMenu must resolve before the game can leave its login screen.
    const finish = () => {
      if (['error', 'disconnected'].includes(ui.state?.phase)) {
        clearInterval(watch);
        close();
      } else if (ui.loaded && ui.state?.phase === 'ready') {
        clearInterval(watch);
        setPercent(100);
        message.textContent = 'Sẵn sàng vào game';
        setTimeout(close, 320);
      } else if (performance.now() - started > 15000) {
        clearInterval(watch);
        close();
      }
    };
    const started = performance.now();
    const watch = setInterval(finish, 80);
  } catch (error) {
    message.textContent = error.message || 'Không thể tải tài nguyên.';
    retry.hidden = false;
    throw error;
  }
}

const MAX_OPENING_BYTES = 6 * 1024 * 1024;
const MAX_OPENING_FILES = 6;

export function versionedAssetURL(asset) {
  return `${asset.url}${asset.url.includes('?') ? '&' : '?'}v=${asset.sha256}`;
}

export class OpeningAssets {
  constructor(key) {
    this.key = key;
    this.controller = new AbortController();
    this.downloads = new Map();
    this.bytes = 0;
  }

  add(resources, resolvePath) {
    if (this.controller.signal.aborted || this.started) return;
    for (const asset of resources) {
      if (!asset?.url || !/^[a-f0-9]{64}$/i.test(asset.sha256 || '') || !(asset.bytes > 0)) continue;
      const url = resolvePath(versionedAssetURL(asset));
      if (this.downloads.has(url) || this.bytes + asset.bytes > MAX_OPENING_BYTES) continue;
      if (this.downloads.size === MAX_OPENING_FILES) break;
      this.bytes += asset.bytes;
      const signal = AbortSignal.any([this.controller.signal, AbortSignal.timeout(12000)]);
      const download = fetch(url, { cache: 'force-cache', priority: 'low', signal })
        .then(response => response.ok ? response.arrayBuffer() : null)
        .catch(() => null);
      this.downloads.set(url, download);
    }
  }

  get(url) {
    return this.downloads.get(url);
  }

  cancel() {
    this.controller.abort();
    this.downloads.clear();
  }
}
