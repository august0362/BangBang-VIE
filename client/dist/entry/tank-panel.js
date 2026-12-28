// The native selector replaces the contents of one persistent tooltip on each
// hover, pin or skin change. Leave ownership, focus, escape and dismissal to it.
function formatDescription(block) {
  const lines = document.createDocumentFragment();
  let line = document.createElement('div');
  function endLine() {
    const text = line.textContent.trim();
    if (text) {
      if (text.startsWith('◆')) {
        line.className = 'vie-skill-phase';
      } else if (text.startsWith('•')) {
        line.className = 'vie-skill-point';
      } else if (/^Hồi chiêu\b/iu.test(text)) {
        line.className = 'vie-skill-recharge';
      }
      lines.append(line);
    }
    line = document.createElement('div');
  }
  for (const run of block.children) {
    const parts = run.textContent.split(/\r?\n/);
    for (const [index, text] of parts.entries()) {
      if (index) endLine();
      if (!text) continue;
      const span = document.createElement('span');
      span.textContent = text;
      if (run.style.color) span.className = /\d/.test(text) ? 'vie-stat' : 'vie-emphasis';
      line.append(span);
    }
  }
  endLine();
  block.replaceChildren(lines);
}

function decorate(panel) {
  const intro = panel.querySelector('.m81-selection-info-intro');
  if (!intro || intro.dataset.formatted) return;
  intro.dataset.formatted = 'true';
  const details = intro.textContent.split('\n').filter(Boolean);
  intro.replaceChildren(...details.map(text => {
    const part = document.createElement('span');
    part.textContent = text;
    return part;
  }));
  panel.querySelectorAll('.m81-selection-info-description').forEach(formatDescription);
}

const shell = document.getElementById('m8-shell');
const content = new MutationObserver(([record]) => decorate(record.target));
const pending = new MutationObserver(observeSelection);
function observeSelection() {
  pending.disconnect();
  content.disconnect();
  if (shell.dataset.screen !== 'selecting') return;
  const panel = shell.querySelector('.m81-selection-info');
  if (panel) {
    decorate(panel);
    content.observe(panel, { childList: true });
  } else {
    pending.observe(shell, { childList: true, subtree: true });
  }
}
new MutationObserver(observeSelection).observe(shell, { attributes: true, attributeFilter: ['data-screen'] });
observeSelection();
