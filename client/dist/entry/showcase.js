const ASSETS = new URL('./portraits-v1/', import.meta.url);
const REDUCED_MOTION = matchMedia('(prefers-reduced-motion: reduce)');
const ROTATE_MS = 11000;
const images = new Map();
let catalog;

const STAGE = `
  <section class="vie-exhibit" aria-label="Triển lãm tank">
    <div class="vie-exhibit-stage" aria-hidden="true">
      <div class="vie-exhibit-halo"></div>
      <div class="vie-exhibit-lights"></div>
      <div class="vie-exhibit-platform"></div>
      <div class="vie-exhibit-ring"></div>
      <div class="vie-exhibit-ring vie-exhibit-ring-inner"></div>
      <div class="vie-exhibit-shadow"></div>
      <div class="vie-exhibit-native-halo"></div>
      <div class="vie-exhibit-model"><canvas></canvas><canvas></canvas></div>
      <div class="vie-exhibit-particles"></div>
      <div class="vie-exhibit-flash"></div>
    </div>
    <div class="vie-exhibit-dock">
      <div class="vie-exhibit-caption">
        <h2 data-tank>Triển lãm tank</h2>
        <p data-skin></p>
      </div>
      <div class="vie-exhibit-actions" role="group" aria-label="Chọn mẫu trưng bày">
        <button type="button" data-action="tank" disabled>
          <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M3 6h3c4 0 6 12 10 12h5m-4-4 4 4-4 4M3 18h3c1.5 0 2.6-1.6 3.6-3.6M14 8c.6-1.1 1.2-2 2-2h5m-4-4 4 4-4 4"/></svg>
          Đổi tank
        </button>
        <button type="button" data-action="skin" disabled>
          <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3Zm0 9 8-4.5M12 12 4 7.5M12 12v9M8 5.3l8 4.5"/></svg>
          Đổi skin
        </button>
      </div>
    </div>
    <span class="vie-exhibit-announcement" role="status" aria-live="polite"></span>
  </section>`;

function readCatalog() {
  return catalog ??= fetch(new URL('catalog.json', ASSETS))
    .then(response => {
      if (!response.ok) throw new Error('Tank catalog unavailable');
      return response.json();
    })
    .catch(error => {
      catalog = undefined;
      throw error;
    });
}

function sprite(id) {
  const cached = images.get(id);
  if (cached) {
    images.delete(id);
    images.set(id, cached);
    return cached;
  }
  const image = new Image();
  image.src = new URL(`${id}.webp`, ASSETS);
  const loaded = image.decode().then(() => image).catch(error => {
    images.delete(id);
    throw error;
  });
  images.set(id, loaded);
  if (images.size > 5) images.delete(images.keys().next().value);
  return loaded;
}

function randomIndex(length, except = -1) {
  const index = Math.floor(Math.random() * (length - Number(except >= 0)));
  return index < except || except < 0 ? index : index + 1;
}

class TankShowcase extends HTMLElement {
  connectedCallback() {
    if (!this.view) this.build();
    this.observer.observe(this);
    document.addEventListener('visibilitychange', this.onVisibility);
    REDUCED_MOTION.addEventListener('change', this.onVisibility);
    if (!this.model && !this.loadingCatalog) this.load();
  }

  disconnectedCallback() {
    this.observer.disconnect();
    this.visible = false;
    this.stopMotion();
    document.removeEventListener('visibilitychange', this.onVisibility);
    REDUCED_MOTION.removeEventListener('change', this.onVisibility);
    clearTimeout(this.retryTimer);
  }

  build() {
    this.innerHTML = STAGE;
    this.view = this.querySelector('.vie-exhibit');
    this.tankLabel = this.querySelector('[data-tank]');
    this.skinLabel = this.querySelector('[data-skin]');
    this.announcement = this.querySelector('.vie-exhibit-announcement');
    this.tankButton = this.querySelector('[data-action="tank"]');
    this.skinButton = this.querySelector('[data-action="skin"]');
    this.canvases = [...this.querySelectorAll('canvas')];
    this.flash = this.querySelector('.vie-exhibit-flash');
    this.active = 0;
    this.onVisibility = () => this.syncMotion();
    this.tick = now => this.paint(now);
    this.observer = new IntersectionObserver(([entry]) => {
      this.visible = entry.isIntersecting;
      this.syncMotion();
    });
    this.tankButton.addEventListener('click', () => this.changeTank(true));
    this.skinButton.addEventListener('click', () => {
      const { looks } = this.manifest.tanks[this.tankIndex];
      this.select(this.tankIndex, (this.skinIndex + 1) % looks.length, true);
    });

    const particles = this.querySelector('.vie-exhibit-particles');
    for (let index = 0; index < 25; index++) {
      const mote = document.createElement('i');
      mote.style.cssText = `--x:${8 + (index * 37 % 84)}%;--y:${30 + (index * 19 % 54)}%;--size:${2 + (index % 4)}px;--drift:${(index % 7 - 3) * 14}px;--duration:${5 + index % 7}s;--delay:-${index * .73}s`;
      particles.append(mote);
    }
  }

  async load() {
    this.loadingCatalog = true;
    try {
      this.manifest = await readCatalog();
      for (const canvas of this.canvases) {
        canvas.width = canvas.height = this.manifest.cell;
      }
      if (this.isConnected) await this.changeTank(false);
    } catch {
      this.manifest = undefined;
      if (!this.isConnected) return;
      this.skinLabel.textContent = 'Đang tải mẫu trưng bày…';
      this.retryTimer = setTimeout(() => this.load(), 5000);
    } finally {
      this.loadingCatalog = false;
    }
  }

  changeTank(announce) {
    const tanks = this.manifest.tanks;
    const index = randomIndex(tanks.length, this.tankIndex);
    return this.select(index, randomIndex(tanks[index].looks.length), announce);
  }

  async select(tankIndex, skinIndex, announce) {
    if (this.loading) return;
    this.loading = true;
    clearTimeout(this.rotationTimer);
    this.view.setAttribute('aria-busy', 'true');
    const tank = this.manifest.tanks[tankIndex];
    const look = tank.looks[skinIndex];
    try {
      const image = await sprite(look.id);
      if (!this.isConnected) return;
      this.canvases[this.active].classList.remove('is-active');
      this.active = 1 - this.active;
      const canvas = this.canvases[this.active];
      this.model = { ...look, image, context: canvas.getContext('2d'), since: performance.now(), painted: -1 };
      this.draw(this.model.since);
      canvas.classList.add('is-active');
      this.tankIndex = tankIndex;
      this.skinIndex = skinIndex;
      this.dataset.tankId = tank.id;
      this.dataset.skinId = look.id;
      this.view.style.setProperty('--tank-color', look.color);
      this.tankLabel.textContent = tank.name;
      this.skinLabel.textContent = look.name;
      this.tankButton.disabled = this.skinButton.disabled = false;
      if (announce) this.announcement.textContent = `${tank.name}, skin ${look.name}`;
      if (!REDUCED_MOTION.matches) {
        this.flash.getAnimations().forEach(animation => animation.cancel());
        this.flash.animate([{ opacity: .72 }, { opacity: 0 }], { duration: 700, easing: 'ease-out' });
      }
    } catch (error) {
      if (!this.model) throw error;
      if (announce) this.announcement.textContent = 'Chưa tải được mẫu này. Hãy thử lại.';
    } finally {
      this.loading = false;
      this.view.removeAttribute('aria-busy');
      this.syncMotion();
    }
  }

  draw(now) {
    const { image, context, since, frames, step } = this.model;
    const elapsed = REDUCED_MOTION.matches ? 0 : Math.max(0, now - since);
    const frame = frames[Math.floor(elapsed / step) % frames.length];
    if (this.model.painted === frame) return;
    this.model.painted = frame;
    const { cell, columns } = this.manifest;
    context.clearRect(0, 0, cell, cell);
    context.drawImage(image, frame % columns * cell, Math.floor(frame / columns) * cell,
      cell, cell, 0, 0, cell, cell);
  }

  paint(now) {
    this.draw(now);
    this.frameRequest = requestAnimationFrame(this.tick);
  }

  stopMotion() {
    cancelAnimationFrame(this.frameRequest);
    clearTimeout(this.rotationTimer);
    this.frameRequest = this.rotationTimer = undefined;
  }

  syncMotion() {
    this.stopMotion();
    if (!this.model || !this.visible || document.hidden) return;
    if (REDUCED_MOTION.matches) {
      this.draw(this.model.since);
      return;
    }
    if (this.model.frames.length > 1) this.frameRequest = requestAnimationFrame(this.tick);
    if (this.hasAttribute('autoplay') && !this.loading) {
      this.rotationTimer = setTimeout(() => this.changeTank(false), ROTATE_MS);
    }
  }
}

customElements.define('vie-tank-showcase', TankShowcase);
