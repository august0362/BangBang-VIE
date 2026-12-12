const shell = document.getElementById('m8-shell');
const testButton = (root, id) => root.querySelector(`button[data-testid="${id}"]`);

let queueRequest = false;
let feedback = '';
let feedbackAccount;
let timer;
let content;
let panel;

async function toggleQueue() {
  const client = window.__bbClient;
  const state = client?.state;
  if (queueRequest || state?.phase !== 'ready' || state.play.phase !== 'lobby' || state.play.busy) return;
  const queue = state.multiplayer?.queue;
  if (queue?.status === 'reserved') return;
  queueRequest = true;
  feedback = '';
  sync();
  try {
    if (queue?.active) await client.cancelRanked();
    else await client.startRanked();
  } catch (error) {
    feedback = error?.message || 'Chưa thể tìm trận. Thử lại.';
  } finally {
    queueRequest = false;
    sync();
  }
}

function makePanel(root) {
  const group = document.createElement('div');
  group.className = 'vie-play-actions';
  group.dataset.testid = 'vie-play-actions';
  const findMatch = document.createElement('button');
  findMatch.type = 'button';
  findMatch.textContent = 'Tìm trận';
  findMatch.className = 'vie-play-primary';
  findMatch.dataset.testid = 'vie-hall-find-match';
  findMatch.addEventListener('click', toggleQueue);
  const status = document.createElement('p');
  status.className = 'vie-play-status';
  status.setAttribute('role', 'status');
  group.append(findMatch, status);
  for (const [id, label, kind] of [
    ['m81-open-create-room', 'Tạo phòng', 'create'],
    ['m84-find-room', 'Nhập mã phòng', 'join'],
    ['m82-quick-join', 'Chơi với bot', 'bot'],
  ]) {
    const node = testButton(root, id);
    if (!node) continue;
    node.classList.add('vie-play-secondary', `vie-play-hall-${kind}`);
    node.textContent = label;
    node.setAttribute('aria-label', label);
    node.title = label;
  }
  root.append(group);
  return { group, findMatch, status };
}

function sync() {
  const state = window.__bbClient?.state;
  if (state?.accountId !== feedbackAccount) {
    feedbackAccount = state?.accountId;
    feedback = '';
  }
  const inArena = shell.dataset.screen === 'hall' && content && testButton(content, 'm82-quick-join');
  if (!inArena) {
    clearInterval(timer);
    timer = undefined;
    panel?.group.remove();
    panel = undefined;
    return;
  }
  if (!timer) timer = setInterval(sync, 250);
  if (!panel || panel.group.parentElement !== content) panel = makePanel(content);

  const queue = state?.multiplayer?.queue;
  const ready = state?.phase === 'ready' && state.play.phase === 'lobby' && !state.play.busy;
  const reserved = queue?.status === 'reserved';
  panel.findMatch.disabled = !ready || queueRequest || reserved;
  const caption = queue?.active && !reserved ? 'Hủy tìm trận' : 'Tìm trận';
  if (panel.findMatch.textContent !== caption) panel.findMatch.textContent = caption;
  const message = feedback || (reserved ? 'Đã ghép trận…'
    : queue?.active ? 'Đang chờ đối thủ…' : 'Ghép 1v1 xếp hạng');
  if (panel.status.textContent !== message) panel.status.textContent = message;
}

function attachContent() {
  const next = shell.querySelector('.m8-content');
  if (next !== content) {
    contentChanges.disconnect();
    content = next;
    if (content) contentChanges.observe(content, { childList: true });
  }
  sync();
}

const contentChanges = new MutationObserver(sync);
new MutationObserver(attachContent).observe(shell, {
  attributes: true,
  attributeFilter: ['data-screen'],
  childList: true,
});
attachContent();
