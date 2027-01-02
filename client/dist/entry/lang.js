/*
 * English for Bang Bang VIE. The game itself stays Vietnamese: this classic script runs before the
 * bundles and, when the player chose English, replaces each text at the moment it reaches the page,
 * a canvas or the skill catalog. A text without English stays Vietnamese (bbLang.missing() lists them).
 *
 * Dictionary: lang/en/*.json -> tools/english.py -> assets/html5/m90_english_texts.json
 *   texts    Vietnamese text with every number written as ¤ -> English with ¤0¤, ¤1¤ … in its place
 *   patterns [Vietnamese with {a} {b}, English with {a} {b}]
 *   images   path of a picture with Vietnamese letters -> path of its English twin
 *   words    [English, Vietnamese, example, Vietnamese example, other forms]
 */
(function () {
  'use strict';
  if (globalThis.bbLang) return;

  const KEY = 'bb_lang', HINTS = 'bb_lang_hints', DATA = './m90_english_texts.json';
  const read = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const write = (key, value) => { try { localStorage.setItem(key, value); } catch { /* private mode */ } };
  const english = read(KEY) === 'en';

  const NUMBER = /\d+(?:[.,]\d+)*/g;
  const VIETNAMESE = /[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]/i;
  const ONE = /(?<![\p{L}\d.,~\/–-]|(?:Level|Lv|Stage|Chapter|Round|Page|Wave|Phase|Skill|Form|Press|Type|Tier|Team|Player|Season|Slot) )1 ((?:(?:more|extra|enemy|teammate|basic|valid|active|passive|rank|Ranked|Gold|Silver|Bound|mark|star|sword) (?:repair |gun )?)?)(second|minute|hour|day|week|month|time|stack|charge|hit|shot|bullet|target|tank|monster|turn|use|round|level|point|star|slot|page|item|shard|card|ticket|pack|chest|coin|kill|death|assist|win|player|teammate|vote|unit|mark|clone|arrow|sword|bolt|bomb|piece|minion|match|box|enem|all|wave|skill|turret|bot|map|invitation|chip|packet|mission|medal|message|character|member|receiver|attack|file)(s|es|ies)\b/giu;

  function number(text) {
    if (/^[1-9]\d{0,2}(?:\.\d{3})+$/.test(text)) return text.replaceAll('.', ',');
    if (/^[1-9]\d{0,2}(?:,\d{3})+$/.test(text)) return text;
    return text.replace(',', '.');
  }
  const one = text => text.replace(ONE, (_, kind, noun, end) => '1 ' + kind + noun + (end === 'ies' ? 'y' : ''));
  const plain = text => String(text ?? '').normalize('NFC').replace(/_END\.#(?=#)/g, '_END#.').replace(/#ENTER#/g, '\n')
    .replace(/#COLOR_[^_#]*_|_END#?|<[^>]*>/g, '').replace(/#(?:PH|EN)_([^#]*?)_(?:IC|ER)#/g, '$1')
    .replace(/[ \t\u00a0]+/g, ' ').replace(/ *\n */g, '\n').trim();

  function translator(data) {
    const texts = new Map(Object.entries(data.texts || {}));
    const patterns = (data.patterns || []).map(([vi, en]) => {
      const names = [], parts = vi.split(/\{(\w)\}/), any = vi.includes('\n') ? '([\\s\\S]+?)' : '(.+?)';
      const source = parts.map((part, i) => {
        if (i % 2 === 0) return part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const seen = names.indexOf(part);
        if (seen >= 0) return '\\' + (seen + 1);
        names.push(part);
        return any;
      }).join('');
      const literal = parts.filter((_, i) => i % 2 === 0);
      return {test: new RegExp('^' + source + '$'), names, en,
        anchor: literal.reduce((a, b) => b.length > a.length ? b : a, ''), size: literal.join('').length};
    }).sort((a, b) => b.size - a.size);
    const cache = new Map(), missing = new Set();

    function exact(text) {
      const numbers = [];
      const en = texts.get(text) ?? texts.get(text.replace(NUMBER, n => (numbers.push(n), '¤')));
      return en === undefined ? undefined : one(en.replace(/¤(\d+)¤/g, (_, i) => number(numbers[i])));
    }
    // A label with its punctuation: "• Hồi chiêu:" is looked up as "Hồi chiêu".
    function edges(text) {
      const [, head, body, tail] = /^([\s·|,:;•◆✦◎↓✓✗⚠\-–—(["“'×+]*)([\s\S]*?)([\s·|,:;.!?…)\]"”'×]*)$/.exec(text);
      if (!body || body === text) return undefined;
      for (const [a, b, c] of [[head, body + tail, ''], ['', head + body, tail], [head, body, tail]]) {
        if (b === text) continue;
        const en = exact(b);
        if (en !== undefined) return a + en + c;
      }
    }
    // A name with its amount: "Thể lực ×50", "Giáp vật lý +2", "Nhận ngay (3)", and the bot "Triệu Vân 1".
    function amount(text) {
      const found = /^(\d[\d.,]*\s?[×x]\s?)?(.*?\p{L}.*?)(\s*(?:[×x+\-−]\s?\d[\d.,]*%?|\(\d[\d.,/]*\))| \d)?$/u.exec(text);
      if (!found || !found[1] && !found[3]) return undefined;
      const en = exact(found[2]) ?? edges(found[2]);
      return en === undefined ? undefined : (found[1] || '').replace(NUMBER, number) + en + (found[3] || '').replace(NUMBER, number);
    }
    function pattern(text) {
      let first;
      for (const {test, names, en, anchor} of patterns) {
        if (!text.includes(anchor)) continue;
        const found = test.exec(text);
        if (!found) continue;
        const out = one(en.replace(/\{(\w)\}/g, (all, name) => {
          const value = found[names.indexOf(name) + 1];
          if (value === undefined) return all;
          return exact(value) ?? amount(value) ?? edges(value) ?? parts(value) ?? value.replace(NUMBER, number);
        }));
        if (!VIETNAMESE.test(out)) return out;
        first ??= out; // a part is still Vietnamese: another pattern may cut the text better
      }
      return first;
    }
    // Several texts joined by the game: translate every part that is known.
    function parts(text) {
      for (const mark of ['\n', ' · ', ' | ', ' — ', ' – ', /(?<=[.!?…]) /, ': ', ' / ', ', ']) {
        const list = text.split(mark);
        if (list.length < 2) continue;
        const all = mark === ' / ' || mark === ', '; // never leave half a sentence in Vietnamese
        let known = false, unknown = false;
        const out = list.map(part => {
          const core = part.trim();
          const en = core && (whole(core) ?? (mark === ', ' ? undefined : parts(core)));
          if (en === undefined || en === '') { unknown ||= /\p{L}/u.test(core); return part; }
          known = true;
          return part.replace(core, () => en);
        });
        if (known && !(all && unknown)) return out.join(typeof mark === 'string' ? mark : ' ');
      }
    }
    const whole = text => exact(text) ?? amount(text) ?? edges(text) ?? pattern(text);

    function translate(text, quiet = false) {
      if (typeof text !== 'string' || !/\p{L}/u.test(text)) return text;
      let out = cache.get(text);
      if (out !== undefined) return out;
      const core = text.normalize('NFC').replace(/[ \t\u00a0]+/g, ' ').trim();
      const en = whole(core) ?? parts(core);
      out = en === undefined ? text : text.match(/^\s*/)[0] + en + text.match(/\s*$/)[0];
      if (!quiet && VIETNAMESE.test(out) && !text.startsWith('Key words:')) missing.add(text);
      if (cache.size > 6000) cache.clear();
      cache.set(text, out);
      return out;
    }
    return {translate, exact, missing};
  }

  // ---- skill, buff and item texts of the catalogs -------------------------------------------
  const TYPE = {Skill: 'f108e3', Passive: 'f108e3', 'Basic Attack': 'e88f1c', Physical: 'ffae0d',
    Energy: 'df84f3', True: 'fff333', Projectile: '1bc38e'};
  const colour = (hex, text) => `#COLOR_${hex}_${text}_END#`;
  function paint(text) {
    return text.split('\n').map((line, index) => {
      if (line.startsWith('◆')) return colour('ffd24a', line);
      if (line.startsWith('Cooldown:')) return colour('7fd8ff', line);
      const types = line.split(' · ');
      if (index === 0 && TYPE[types[0]]) return types.map(type => TYPE[type] ? colour(TYPE[type], type) : type).join(' · ');
      return line.replace(/(?<![\w.,])\d+(?:[.,]\d+)*(?:%|(?: seconds?| units?)\b)?/g, found => colour('00ff00', found));
    }).join('#ENTER#');
  }

  const api = globalThis.bbLang = {
    lang: english ? 'en' : 'vi', plain, translator, paint,
    t: text => text,
    lobby() {}, battle() {},
    missing: () => [],
    ready: Promise.resolve(),
    get hints() { return read(HINTS) !== 'off'; },
    set hints(on) { write(HINTS, on ? 'on' : 'off'); },
    choose(lang) {
      if (lang === api.lang) return;
      write(KEY, lang);
      location.reload();
    },
    control,
  };

  // The language buttons: on the sign-in page, the account page and in Settings.
  function control(document, {locked = false} = {}) {
    const group = document.createElement('div');
    group.className = 'bb-lang';
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', english ? 'Language' : 'Ngôn ngữ');
    for (const [lang, label] of [['vi', 'Tiếng Việt'], ['en', 'English']]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.append(label);
      button.lang = lang;
      button.dataset.testid = 'lang-' + lang;
      button.setAttribute('aria-pressed', String(api.lang === lang));
      button.disabled = locked && api.lang !== lang;
      if (button.disabled) button.title = english ? 'Change the language in the lobby.' : 'Hãy đổi ngôn ngữ khi ở sảnh.';
      button.addEventListener('click', () => api.choose(lang));
      group.append(button);
    }
    if (english) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = api.hints;
      box.addEventListener('change', () => { api.hints = box.checked; });
      label.append(box, 'Show key words');
      group.append(label);
    }
    return group;
  }

  const page = globalThis.document;
  if (!page?.documentElement) return;

  const placeControl = () => {
    const shell = page.getElementById('m8-shell');
    const box = control(page);
    box.classList.add('bb-lang-page');
    page.body.append(box);
    if (!shell) return;
    const sync = () => { box.hidden = shell.dataset.screen !== 'login'; };
    new MutationObserver(sync).observe(shell, {attributes: true, attributeFilter: ['data-screen']});
    sync();
  };
  if (page.readyState === 'loading') page.addEventListener('DOMContentLoaded', placeControl, {once: true});
  else placeControl();
  if (!english) return;

  // ---- English is on -------------------------------------------------------------------------
  page.documentElement.lang = 'en';
  const locale = value => value === 'vi-VN' || value === 'vi' ? 'en-US' : value;
  for (const name of ['NumberFormat', 'DateTimeFormat']) {
    const Native = Intl[name];
    const fix = ([first, ...rest]) => [name === 'DateTimeFormat' && locale(first) !== first ? 'en-GB' : locale(first), ...rest];
    Intl[name] = new Proxy(Native, {
      construct: (target, args) => new target(...fix(args)),
      apply: (target, _, args) => target(...fix(args)),
    });
  }
  const numberText = Number.prototype.toLocaleString;
  Number.prototype.toLocaleString = function (lang, options) { return numberText.call(this, locale(lang), options); };
  for (const name of ['toLocaleString', 'toLocaleDateString', 'toLocaleTimeString']) {
    const native = Date.prototype[name];
    Date.prototype[name] = function (lang, options) {
      return native.call(this, locale(lang) === lang ? lang : 'en-GB', options);
    };
  }

  let words = [], dictionary = null, images = {};
  const t = text => dictionary ? dictionary.translate(text) : text;
  api.t = t;
  api.missing = () => [...(dictionary?.missing || [])];

  const shown = new WeakMap(); // text node -> {vi, en}
  const attrs = new WeakMap(); // element -> {title: {vi, en}, …}
  const ATTRIBUTES = ['title', 'placeholder', 'aria-label', 'alt'];
  const CHAT = '[data-message-id],.m16-chat-line,.m16-chat-preview-text,.bb-match-log';
  const OFF = 'script,style,textarea,.bb-lang,.bb-word';

  const text = Object.getOwnPropertyDescriptor(Node.prototype, 'textContent');
  const rawText = node => text.get.call(node);
  function original(node) {
    const record = shown.get(node);
    const now = rawText(node);
    return record && record.en === now ? record.vi : now;
  }
  Object.defineProperty(Node.prototype, 'textContent', {
    configurable: true, enumerable: true,
    // The game compares and reads its own Vietnamese text.
    get() {
      if (this.nodeType === 3) return original(this);
      const first = this.firstChild;
      if (!first || this.nodeType !== 1 && this.nodeType !== 11) return rawText(this);
      if (first === this.lastChild && first.nodeType === 3) return original(first);
      let out = '';
      const walk = page.createTreeWalker(this, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) out += original(walk.currentNode);
      return out;
    },
    set(value) {
      const vi = value == null ? '' : String(value), en = vi && t(vi);
      if (!vi || en === vi || this.nodeType !== 1 && this.nodeType !== 3) { text.set.call(this, value); return; }
      text.set.call(this, en);
      const node = this.nodeType === 3 ? this : this.firstChild;
      if (node) shown.set(node, {vi, en});
    },
  });

  function showText(node) {
    const parent = node.parentElement;
    if (!parent || parent.closest(OFF)) return;
    const vi = original(node);
    let en = t(vi);
    // Never touch what players write: in a chat only whole sentences of the game are translated.
    if (en !== vi && parent.closest(CHAT) && !(vi.length > 19 && dictionary.exact(vi.trim()) !== undefined)) en = vi;
    if (rawText(node) === en) return;
    shown.set(node, {vi, en});
    text.set.call(node, en);
  }
  function showAttribute(element, name) {
    if (element.closest(OFF)) return;
    const now = element.getAttribute(name);
    if (!now) return;
    const all = attrs.get(element) || {};
    if (all[name]?.en === now) return;
    const en = t(now);
    if (en === now) return;
    all[name] = {vi: now, en};
    attrs.set(element, all);
    element.setAttribute(name, en);
  }
  function showTree(root) {
    if (root.nodeType === 3) { showText(root); return; }
    if (root.nodeType !== 1) return;
    const walk = page.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let node = root; node; node = walk.nextNode()) {
      if (node.nodeType === 3) showText(node);
      else {
        for (const name of ATTRIBUTES) if (node.hasAttribute(name)) showAttribute(node, name);
        if (node.localName === 'img' && twin(source.get.call(node))) node.src = source.get.call(node);
      }
    }
  }
  const observer = new MutationObserver(records => {
    if (!dictionary) return;
    for (const record of records) {
      if (record.type === 'childList') for (const node of record.addedNodes) { if (node.isConnected) { showTree(node); teach(node); } }
      else if (record.type === 'attributes') showAttribute(record.target, record.attributeName);
      else showText(record.target);
    }
  });
  observer.observe(page.documentElement, {childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ATTRIBUTES});

  // Pictures with Vietnamese letters. The game still reads the address it has set.
  const source = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
  const pictures = new WeakMap(); // image -> {vi, en}
  function twin(address) {
    if (!address) return undefined;
    let url;
    try { url = new URL(address, page.baseURI); } catch { return undefined; }
    return images[url.pathname] && new URL(images[url.pathname], url).href;
  }
  Object.defineProperty(HTMLImageElement.prototype, 'src', {
    configurable: true, enumerable: true,
    get() {
      const now = source.get.call(this), record = pictures.get(this);
      return record?.en === now ? record.vi : now;
    },
    set(value) {
      const en = twin(value);
      if (en) pictures.set(this, {vi: new URL(value, page.baseURI).href, en});
      source.set.call(this, en || value);
    },
  });

  const canvas = globalThis.CanvasRenderingContext2D?.prototype;
  for (const name of ['fillText', 'strokeText', 'measureText']) {
    const native = canvas?.[name];
    if (native) canvas[name] = function (value, ...rest) { return native.call(this, t(String(value)), ...rest); };
  }
  for (const name of ['alert', 'confirm', 'prompt']) {
    const native = globalThis[name];
    if (native) globalThis[name] = (message, ...rest) => native.call(globalThis, t(message), ...rest);
  }

  // ---- catalogs: descriptions are drawn in coloured pieces, so they change at the source -----
  const DESCRIPTIONS = ['description', 'description2', 'szDesc', 'szDesc2', 'szBuffDesc', 'tips'];
  function keyWords(en) {
    if (!api.hints) return '';
    const found = words.filter(word => word.test.test(en)).slice(0, 4);
    return found.length ? '\n\nKey words: ' + found.map(word => word.en + ' = ' + word.vi).join(' · ') : '';
  }
  function describe(source, skill) {
    const vi = plain(source);
    const en = dictionary.exact(vi) ?? dictionary.translate(vi, true);
    if (!vi || en === vi) return source;
    if (skill) return paint(en) + (keyWords(en) && '#ENTER##ENTER#' + colour('9fb6c8', keyWords(en).trim()));
    return /#(?:COLOR|PH|EN)_/.test(source) ? paint(en) : en.replaceAll('\n', source.includes('#ENTER#') ? '#ENTER#' : '\n');
  }
  function patch(map, skill = false) {
    if (!map || !dictionary) return;
    for (const [id, row] of Object.entries(map)) {
      if (!row || typeof row !== 'object') continue;
      let target = row;
      for (const field of DESCRIPTIONS) {
        if (typeof row[field] !== 'string' || !row[field]) continue;
        const short = field.endsWith('2');
        const en = short && skill ? plain(describe(row[field.slice(0, -1)] || row[field], false)) : describe(row[field], skill);
        if (en === row[field]) continue;
        if (target === row && Object.isFrozen(row)) map[id] = target = {...row};
        // Gift packs are recognised by words in the Vietnamese description.
        if (field === 'description') target.viDescription = row.description;
        target[field] = en;
      }
    }
  }
  api.lobby = lobby => {
    const {garage, account, hud} = lobby;
    patch(garage?.skills, true);
    patch(hud?.skills, true);
    for (const map of [garage?.items, garage?.tanks, account?.cosmetics, account?.guildSkills, account?.guildItems]) patch(map);
  };
  api.battle = scene => {
    patch(scene.skills, true);
    patch(scene.modePresentation?.skillText, true);
    patch(scene.buffs);
  };

  // ---- a word to learn while the game loads ---------------------------------------------------
  function wordCard() {
    const word = words[Math.floor(Math.random() * words.length)];
    const card = page.createElement('aside');
    card.className = 'bb-word';
    const line = (tag, value, lang) => {
      const node = page.createElement(tag);
      node.lang = lang;
      node.append(value);
      return node;
    };
    const head = page.createElement('p');
    head.append(line('strong', word.en, 'en'), ' ', line('span', word.vi, 'vi'));
    card.append(head, line('p', word.example, 'en'), line('p', word.meaning, 'vi'));
    return card;
  }
  function teach(root) {
    if (!words.length || !api.hints || root.nodeType !== 1) return;
    const scene = root.closest('.m86-loading') || root.querySelector('.m86-loading');
    for (const host of [scene, root.querySelector('#loading .vie-departure')]) {
      if (host && !host.querySelector(':scope > .bb-word')) host.append(wordCard());
    }
  }

  api.ready = fetch(new URL(DATA, page.baseURI)).then(response => {
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return response.json();
  }).then(data => {
    dictionary = translator(data);
    images = data.images || {};
    words = (data.words || []).map(([en, vi, example, meaning, forms]) => ({en, vi, example, meaning,
      test: new RegExp('\\b(?:' + [en, ...(forms || [])].join('|') + ')\\b', 'i')}));
    showTree(page.documentElement);
    teach(page.documentElement);
  }).catch(error => console.error('English texts are not available, the game stays Vietnamese.', error));
})();
