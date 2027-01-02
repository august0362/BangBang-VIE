const shell = globalThis.document?.getElementById('m8-shell');
const testButton = (root, id) => root.querySelector(`button[data-testid="${id}"]`);
const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };

const SIZES = [1, 3, 5];
const RANKED = 'ranked';
const RANDOM_MAP = 'random_pk';
const EVENT = 'event:';
const SIZE_KEY = 'vie_match_size';

let size = 1;
// In a party room the captain may also pick ranked, which is always 5v5, or an event (a tile after the maps).
let partyRanked = false;
try { size = SIZES.find(n => String(n) === localStorage.getItem(SIZE_KEY)) || 1; } catch { /* private mode */ }
let queueRequest = false;
let feedback = '';
let feedbackAccount;
let timer;
let content;
let panel;
let party;

const state = () => window.__bbClient?.state;
const queue = () => state()?.multiplayer?.queue;
const idle = phase => state()?.phase === 'ready' && state().play.phase === phase && !state().play.busy;
const partyRoom = () => {
  const room = state()?.play.phase === 'room' ? state().multiplayer?.room : null;
  return room?.rank_party && room.phase === 'waiting' ? room : null;
};

async function request(phase, action) {
  if (queueRequest || !idle(phase) || queue()?.status === 'reserved') return;
  queueRequest = true;
  feedback = '';
  sync();
  try {
    await action(window.__bbClient);
  } catch (error) {
    feedback = error?.message || 'Chưa thể tìm trận. Thử lại.';
  } finally {
    queueRequest = false;
    sync();
  }
}

const toggleQueue = () => request('lobby', client => queue()?.active ? client.cancelRanked()
  : inRanked() ? client.startRanked(5, true) : client.startRanked(size));
const togglePartyQueue = () => request('room', client => queue()?.active ? client.cancelRanked()
  : client.startRanked(partyRanked ? 5 : size, partyRanked, partyRanked ? RANDOM_MAP : party.event ? undefined : party.mode, party.event));
const openParty = () => request('lobby', client => { partyRanked = inRanked(); return client.openRankParty(); });
const inRanked = () => !!content && content.classList.contains('vie-hall-ranked');

function chooseSize(value) {
  feedback = '';
  partyRanked = value === RANKED;
  if (!partyRanked) {
    size = value;
    try { localStorage.setItem(SIZE_KEY, String(value)); } catch { /* private mode */ }
  }
  sync();
}

function makeButton(className, label, testId, onClick) {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = className;
  node.textContent = label;
  node.dataset.testid = testId;
  node.addEventListener('click', onClick);
  return node;
}

// A bar with one pill per mode, and how many people already wait for each.
function makeSizes(values) {
  const bar = document.createElement('div');
  bar.className = 'vie-play-sizes';
  bar.setAttribute('role', 'group');
  bar.setAttribute('aria-label', 'Chế độ');
  const chips = values.map(value => {
    const chip = makeButton('vie-play-size', value === RANKED ? 'Hạng 5v5' : `${value}v${value}`, `vie-match-size-${value}`, () => chooseSize(value));
    const waiting = document.createElement('b');
    chip.append(waiting);
    bar.append(chip);
    return { value, chip, waiting };
  });
  return { bar, chips };
}

function syncSizes(chips, chosen, disabled, people = 1, event) {
  const now = queue();
  const waitingHere = event ? now?.searching_events?.[event] : now?.searching;
  for (const { value, chip, waiting } of chips) {
    const count = (value === RANKED ? now?.searching_ranked : waitingHere?.[value]) || 0;
    const label = value === RANKED ? 'xếp hạng 5v5' : `${value}v${value}`;
    const tooMany = value === 1 && people > 2;
    chip.setAttribute('aria-pressed', String(value === chosen));
    chip.disabled = disabled || tooMany;
    chip.title = tooMany ? 'Đấu 1v1 chỉ dành cho đội 1 hoặc 2 người.'
      : count ? `${count} người đang tìm trận ${label}` : `Tìm trận ${label}`;
    setText(waiting, count ? String(count) : '');
  }
}

function makePanel(root) {
  const group = document.createElement('div');
  group.className = 'vie-play-actions';
  group.dataset.testid = 'vie-play-actions';
  const { bar, chips } = makeSizes(SIZES);
  const findMatch = makeButton('vie-play-primary', 'Tìm trận', 'vie-hall-find-match', toggleQueue);
  const status = document.createElement('p');
  status.className = 'vie-play-status';
  status.setAttribute('role', 'status');
  group.append(bar, findMatch, status);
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
  const team = makeButton('vie-play-secondary vie-play-hall-party', 'Lập đội', 'vie-hall-party', openParty);
  root.append(group, team);
  return { group, chips, findMatch, status, team };
}

function removePanel() {
  panel?.group.remove();
  panel?.team.remove();
  panel = undefined;
}

// A party room is one team of up to five. Opponents and missing teammates come from the queue.
function makeParty(root, roomId) {
  const group = document.createElement('div');
  group.className = 'vie-play-actions vie-party-actions';
  const shell = window.__bbShell;
  // A captain who comes from the event tab wants to play the event shown there.
  const event = shell?.hallKind === 'entertainment' && shell.entModeId;
  if (event) partyRanked = false;
  const { bar, chips } = makeSizes([...SIZES, RANKED]);
  const button = makeButton('vie-play-primary', 'Tìm trận', 'vie-party-find-match', togglePartyQueue);
  const maps = document.createElement('div');
  maps.className = 'vie-party-maps';
  maps.setAttribute('role', 'group');
  maps.setAttribute('aria-label', 'Chọn bản đồ');
  const error = document.createElement('p');
  error.className = 'vie-party-error';
  error.setAttribute('role', 'alert');
  group.append(bar, button, maps, error);
  root.append(group);
  return { group, chips, maps, tiles: [], button, error, roomId, mode: event ? EVENT + event : RANDOM_MAP,
    get event() { return this.mode.startsWith(EVENT) ? this.mode.slice(EVENT.length) : undefined; } };
}

// One picture per map that fits the chosen size; a click chooses it.
function syncMaps(teamSize, ranked, chosen, locked) {
  const key = ranked ? RANKED : teamSize;
  if (party.mapsFor !== key) {
    const maps = window.__bbShell?.partyMaps?.(teamSize) || [];
    if (!maps.length) return;
    party.mapsFor = key;
    party.tiles = (ranked ? maps.slice(0, 1) : maps).map(({ mode, event, name, src }) => {
      const tile = makeButton('vie-party-map', '', `vie-party-map-${mode}`, () => {
        party.mode = mode;
        feedback = '';
        sync();
      });
      const label = document.createElement('span');
      label.textContent = name;
      tile.append(label);
      tile.title = event ? 'Cả đội chơi sự kiện này, máy chọn bản đồ' : mode === RANDOM_MAP ? 'Máy chọn bản đồ, dễ gặp đối thủ nhất' : 'Ghép với người cũng chọn bản đồ này';
      if (src) tile.style.backgroundImage = `url("${src}")`;
      else tile.classList.add('is-random');
      return { mode, tile };
    });
    party.maps.replaceChildren(...party.tiles.map(({ tile }) => tile));
    party.shown = undefined;
  }
  for (const { mode, tile } of party.tiles) {
    tile.setAttribute('aria-pressed', String(mode === chosen));
    tile.disabled = locked;
  }
  // An event tile may be below the visible part of the list.
  if (party.shown !== chosen) {
    party.shown = chosen;
    party.tiles.find(({ mode }) => mode === chosen)?.tile.scrollIntoView?.({ block: 'nearest' });
  }
}

function syncParty(room) {
  content?.classList.toggle('vie-rank-party', !!room);
  if (!room) {
    party?.group.remove();
    party = undefined;
    return;
  }
  if (party?.roomId !== room.room_id || party.group.parentElement !== content) {
    party?.group.remove();
    party = makeParty(content, room.room_id);
    feedback = '';
  }
  const now = queue();
  const searching = now?.active;
  const owner = room.owner_id === state().accountId;
  const people = room.human_count;
  if (size === 1 && people > 2 && !partyRanked) size = 3;
  const chosen = searching ? (now.ranked ? RANKED : now.team_size) : partyRanked ? RANKED : size;
  const locked = !owner || !!searching || !idle('room') || queueRequest;
  party.group.classList.toggle('is-guest', !owner);
  const event = searching ? now.entertainment_mode : party.event;
  syncSizes(party.chips, owner || searching ? chosen : null, locked, people, event);
  const ranked = chosen === RANKED;
  const teamSize = ranked ? 5 : chosen;
  if (!owner || ranked || party.tiles.length && !window.__bbShell.partyMaps(teamSize).some(map => map.mode === party.mode)) party.mode = RANDOM_MAP;
  syncMaps(teamSize, ranked, searching ? event ? EVENT + event : now.mode || RANDOM_MAP : party.mode, locked || ranked);
  setText(party.button, searching ? 'Hủy tìm trận' : owner ? 'Tìm trận' : 'Chờ đội trưởng');
  party.button.classList.toggle('is-stop', !!searching);
  party.button.classList.toggle('is-wait', !owner && !searching);
  party.button.disabled = !owner || !idle('room') || queueRequest || now?.status === 'reserved';
  setText(party.error, feedback);
}

function sync() {
  if (state()?.accountId !== feedbackAccount) {
    feedbackAccount = state()?.accountId;
    feedback = '';
  }
  const room = partyRoom();
  const inRoom = shell.dataset.screen === 'room' && !!content;
  syncParty(inRoom ? room : null);
  const ranked = content && testButton(content, 'rank-play');
  const inArena = shell.dataset.screen === 'hall' && content && (ranked || testButton(content, 'm82-quick-join'));
  if (!inArena) removePanel();
  if (!inArena && !inRoom) {
    clearInterval(timer);
    timer = undefined;
    return;
  }
  if (!timer) timer = setInterval(sync, 250);
  if (!inArena) return;
  if (!panel || panel.group.parentElement !== content) {
    removePanel();
    panel = makePanel(content);
  }
  // The ranked tab has its own older button for the same thing.
  content.classList.toggle('vie-hall-ranked', !!ranked);

  const now = queue();
  const reserved = now?.status === 'reserved';
  const ready = idle('lobby') && !queueRequest;
  syncSizes(panel.chips, now?.active ? now.team_size : size, !!now?.active);
  panel.findMatch.disabled = !ready || reserved;
  setText(panel.findMatch, now?.active && !reserved ? 'Hủy tìm trận' : 'Tìm trận');
  panel.findMatch.classList.toggle('is-stop', !!now?.active && !reserved);
  panel.team.disabled = !ready || !!now?.active;
  panel.team.title = 'Mở phòng đội 5 người, mời bạn rồi cùng tìm trận';
  setText(panel.status, feedback || (reserved ? 'Đã ghép trận…'
    : now?.active ? 'Đang chờ đủ người…' : ranked ? 'Xếp hạng 5v5' : 'Bấm rồi chờ ghép người'));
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

let contentChanges;
if (shell) {
  contentChanges = new MutationObserver(sync);
  new MutationObserver(attachContent).observe(shell, {
    attributes: true,
    attributeFilter: ['data-screen'],
    childList: true,
  });
  attachContent();
}
