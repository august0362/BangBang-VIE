// The selector owns hover, pin, Escape and the close button. It replaces
// the children of the same aside whenever the selected tank or skin changes.
const make = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};

function splitLines(block) {
  const lines = [];
  let line = make('div');
  const finish = () => {
    if (line.textContent.trim()) lines.push(line);
    line = make('div');
  };
  for (const run of block.children) {
    const parts = run.textContent.normalize('NFC').split(/\r?\n/);
    for (const [index, text] of parts.entries()) {
      if (index) finish();
      if (!text) continue;
      const cls = run.style.color ? (/\d/.test(text) ? 'vie-stat' : 'vie-emphasis') : '';
      line.append(make('span', cls, text));
    }
  }
  finish();
  return lines;
}

// Only replace the matching Space paragraphs. If the catalog changes, keep
// the original rich text instead of guessing new values or dropping a line.
export function swordTiers(text) {
  const rows = [...text.matchAll(/(Nhỏ|Vừa|To) \((luôn mở|\d+ Kiếm Ý)\): cỡ ([\d,]+), (\d+%)(?: công)?\./gu)];
  if (rows.length !== 3 || rows.map(m => m[0]).join(' ') !== text) return null;
  return rows.map(([, name, requirement, size, power]) =>
    [name, requirement === 'luôn mở' ? 'Luôn mở' : requirement.split(' ')[0], size, power]);
}

function tierTable(rows) {
  const table = make('table', 'vie-tier-table');
  table.setAttribute('aria-label', 'Các cỡ kiếm khí và chỉ số gốc trước khi tăng theo Kiếm Ý');
  const header = table.createTHead().insertRow();
  for (const label of ['Nhát', 'Kiếm Ý', 'Cỡ gốc', 'Công gốc']) {
    const th = make('th', '', label);
    th.scope = 'col';
    header.append(th);
  }
  const body = table.createTBody();
  for (const [name, ...values] of rows) {
    const row = body.insertRow();
    const th = make('th', '', name);
    th.scope = 'row';
    row.append(th);
    for (const value of values) row.insertCell().textContent = value;
  }
  return table;
}

function waveEffects(text, falloff) {
  const hit = /^Luôn chém nhát nhỏ nhất đang có, xuyên tường và địch, tốc độ ([\d,]+\/giây)\. Chậm ([\d,]+%) trong ([\d,]+ giây), kèm ([\d,]+%) máu đã mất sát thương chuẩn và dấu Quỷ Trảm\.$/u.exec(text);
  const damage = /^Sát thương vật lý giảm đều từ (\d+%) ở tâm xuống (\d+%) ở mép\. Phần sát thương chuẩn giữ nguyên\.$/u.exec(falloff);
  if (!hit || !damage) return null;
  const group = make('div', 'vie-wave');
  const stat = value => make('strong', 'vie-stat', value);
  const summary = make('div');
  summary.append('Chém nhát nhỏ nhất đang có. Kiếm khí xuyên tường và địch với tốc độ ', stat(hit[1]), ', gắn dấu Quỷ Trảm.');
  const rows = make('dl');
  const add = (label, ...values) => {
    const dd = make('dd');
    dd.append(...values);
    rows.append(make('dt', '', label), dd);
  };
  const arrow = make('span', 'vie-falloff');
  arrow.setAttribute('aria-label', 'giảm đều đến');
  add('Vật lý', 'Tâm ', stat(damage[1]), arrow, 'Mép ', stat(damage[2]));
  add('Chuẩn', stat(hit[4]), ' máu đã mất, không đổi');
  add('Làm chậm', stat(hit[2]), ' trong ', stat(hit[3]));
  group.append(summary, rows);
  return group;
}

function trimMarker(line) {
  const run = [...line.children].find(span => span.textContent.trim());
  if (run) run.textContent = run.textContent.replace(/^\s*[◆•]\s*/u, '');
}

function formatDescription(block) {
  const lines = splitLines(block);
  if (!lines.length) return;
  const body = document.createDocumentFragment();
  const meta = make('div', 'vie-skill-meta');
  const first = lines[0].textContent.trim();
  if (/^(Kỹ năng|Nội tại|Đánh thường|Skill|Passive|Basic Attack)(?:\s*·\s*[^·]{1,20})*$/u.test(first)) {
    meta.append(make('span', 'vie-skill-type', first));
    lines.shift();
  }
  // English skill texts end with the words to learn, below the cooldown.
  const words = lines.at(-1)?.textContent.trim().startsWith('Key words:') ? lines.pop() : null;
  const last = lines.at(-1)?.textContent.trim();
  if (/^(?:Hồi chiêu|Cooldown):/.test(last)) {
    const cooldown = last.slice(last.indexOf(':') + 1).trim();
    const timer = make('span', 'vie-skill-timer', cooldown);
    timer.setAttribute('aria-label', last);
    timer.title = last;
    meta.append(timer);
    lines.pop();
  }
  if (meta.childElementCount) body.append(meta);
  const wave = lines.some(line => /^◆\s*KIẾM KHÍ \(3 CỠ\)$/u.test(line.textContent.trim()));
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i], text = line.textContent.trim();
    if (text.startsWith('◆')) {
      trimMarker(line);
      line.className = 'vie-skill-phase';
    } else if (text.startsWith('•')) {
      trimMarker(line);
      if (wave) {
        const content = line.textContent.trim();
        const next = lines[i+1]?.textContent.trim().replace(/^•\s*/, '');
        const effects = waveEffects(content, next);
        if (effects) {
          body.append(effects);
          i++;
          continue;
        }
        const tiers = swordTiers(content);
        if (tiers) {
          body.append(tierTable(tiers));
          continue;
        }
      }
      line.className = 'vie-skill-point';
    } else if (/^(?:Hồi chiêu|Cooldown)/.test(text)) {
      line.className = 'vie-skill-recharge';
    }
    body.append(line);
  }
  if (words) {
    words.className = 'vie-skill-words';
    body.append(words);
  }
  block.replaceChildren(body);
}

function decorate(panel) {
  const intro = panel.querySelector('.m81-selection-info-intro');
  const title = panel.querySelector('.m81-selection-info-name');
  const skills = [...panel.querySelectorAll('.m81-selection-info-skill')];
  if (!intro || !title || intro.dataset.formatted || !skills.length) return;
  intro.dataset.formatted = 'true';
  title.textContent = title.textContent.normalize('NFC');
  panel.setAttribute('role', 'region');
  panel.setAttribute('aria-label', title.textContent);
  const [type, role, ...notes] = intro.textContent.normalize('NFC').split('\n').filter(Boolean);
  intro.textContent = [type, role].filter(Boolean).join(' · ');
  const tabs = make('div', 'vie-skill-tabs');
  tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', 'Kỹ năng');
  function select(index) {
    skills.forEach((skill, i) => {
      const active = i === index;
      const tab = tabs.children[i];
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      skill.hidden = !active;
    });
    skills[index].scrollTop = 0;
  }
  skills.forEach((skill, i) => {
    const label = skill.querySelector('.m81-selection-info-skill-name');
    const icon = skill.querySelector('.m81-selection-info-icon');
    const tab = make('button', 'vie-skill-tab');
    tab.type = 'button';
    tab.id = panel.id + '-tab-' + i;
    tab.setAttribute('role', 'tab');
    skill.id = panel.id + '-skill-' + i;
    skill.tabIndex = 0;
    skill.setAttribute('role', 'tabpanel');
    skill.setAttribute('aria-labelledby', tab.id);
    tab.setAttribute('aria-controls', skill.id);
    label.textContent = label.textContent.normalize('NFC') || 'Kỹ năng ' + (i + 1);
    tab.title = label.textContent;
    if (icon) tab.append(icon);
    tab.append(label);
    tabs.append(tab);
    tab.addEventListener('click', () => select(i));
    tab.addEventListener('keydown', event => {
      const count = skills.length;
      const index = {ArrowLeft: (i + count - 1) % count, ArrowRight: (i + 1) % count,
        Home: 0, End: count - 1}[event.key];
      if (!Number.isInteger(index)) return;
      event.preventDefault();
      select(index);
      tabs.children[index].focus({preventScroll: true});
    });
    formatDescription(skill.querySelector('.m81-selection-info-description'));
    if (notes.length) skill.append(make('div', 'vie-skin-note', notes.join(' ')));
  });
  intro.after(tabs);
  select(0);
}

function watchSelector(shell) {
  const content = new MutationObserver(([record]) => decorate(record.target));
  const pending = new MutationObserver(observeSelection);
  function observeSelection() {
    pending.disconnect();
    content.disconnect();
    if (shell.dataset.screen !== 'selecting') return;
    const panel = shell.querySelector('.m81-selection-info');
    if (panel) {
      decorate(panel);
      content.observe(panel, {childList: true});
    } else {
      pending.observe(shell, {childList: true, subtree: true});
    }
  }
  new MutationObserver(observeSelection).observe(shell, {attributes: true, attributeFilter: ['data-screen']});
  observeSelection();
}

const shell = globalThis.document?.getElementById('m8-shell');
if (shell) watchSelector(shell);
