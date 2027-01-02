// Searching bar, "Ghép trận" panel. The server decides everything:
// this file shows state.multiplayer.queue and sends the player's answer.

const TITLE = 'Ghép trận';
const NOTE_MS = 8000;
const EVENTS = { happy: 'Giải Đấu Vui Vẻ', fireball: 'Đấu Cầu Lửa', firepower: 'Đấu Hỏa Lực', clone: 'Đấu Nhân Bản' };

export const clock = ms => {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
};

export function noteText({ code, who, requeued }) {
  if (who === 'you') {
    return code === 'timeout' ? 'Bạn chưa bấm Sẵn sàng kịp nên đã rời hàng chờ.' : 'Bạn đã từ chối trận và rời hàng chờ.';
  }
  if (who === 'party') {
    return {
      cancelled: 'Đội trưởng đã hủy tìm trận.',
      declined: 'Đồng đội đã từ chối nên cả đội rời hàng chờ.',
      timeout: 'Đồng đội chưa bấm Sẵn sàng kịp nên cả đội rời hàng chờ.',
    }[code] || 'Đồng đội đã rời đội nên đội ngừng tìm trận.';
  }
  const why = {
    declined: 'Có người từ chối trận.',
    timeout: 'Có người chưa bấm Sẵn sàng kịp.',
  }[code] || 'Có người mất kết nối.';
  return why + (requeued ? ' Đang tìm lại, thời gian chờ của bạn được giữ nguyên.' : ' Hãy bấm Tìm trận để tìm lại.');
}

const element = (document, tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
};
const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };

// Everything from outside comes in here, so the panel can be tested without a browser.
export function createMatchView({ document, stage, getClient, frame, sound, avatar = () => null, now = Date.now }) {
  const make = (...args) => element(document, ...args);
  const button = (className, label, testId, onClick) => {
    const node = make('button', className, label);
    node.type = 'button';
    node.dataset.testid = testId;
    node.addEventListener('click', onClick);
    return node;
  };

  const bar = make('section', 'vie-match-bar');
  const barText = make('strong', 'vie-match-bar-text');
  const barPeople = make('span', 'vie-match-bar-people');
  const barWords = make('div', 'vie-match-bar-words');
  const cancel = button('vie-match-button is-red', 'Hủy tìm', 'vie-match-cancel', () => send(c => c.cancelRanked()));
  barWords.append(barText, barPeople);
  bar.append(make('i', 'vie-match-radar'), barWords, cancel);
  bar.hidden = true;

  const note = make('p', 'vie-match-note');
  note.setAttribute('role', 'status');
  note.hidden = true;

  const overlay = make('div', 'vie-match');
  overlay.hidden = true;
  stage.append(bar, note, overlay);

  let open = null;
  let noteId = null;
  let noteUntil = 0;
  let sending = false;
  let wasRanked = false;
  let started = false;
  let lastTick = 0;
  let pageTitle = null;

  function say(text) {
    setText(note, text);
    note.hidden = !text;
    noteUntil = now() + NOTE_MS;
  }

  async function send(action) {
    if (sending) return;
    sending = true;
    sync();
    try {
      await action(getClient());
    } catch (error) {
      // The check may end while the answer is on its way; the server's own message explains that.
      if (error?.code !== 'check_expired') say(error?.message || 'Chưa gửi được. Hãy thử lại.');
    } finally {
      sending = false;
      sync();
    }
  }

  function answer(accept) {
    if (!open || open.answered) return;
    open.answered = accept ? 'yes' : 'no';
    if (accept) sound('ui_common');
    const { id } = open;
    send(client => client.answerRanked(id, accept)).then(() => {
      // Still the same check and the server did not count it: let the player press again.
      if (open?.id === id && !open.accepted) { open.answered = ''; sync(); }
    });
  }

  function slots(players, side) {
    const row = make('div', `vie-match-slots is-${side}`);
    for (const player of players) {
      const slot = make('div', 'vie-match-slot'), face = make('i', 'vie-match-face'), picture = avatar(player.avatar_id);
      if (picture) face.append(picture);
      slot.title = player.name;
      slot.append(face, make('span', 'vie-match-name', player.name));
      row.append(slot);
    }
    return row;
  }

  function openPanel(check, size, ranked, event) {
    const panel = frame({ width: 470, height: 400 });
    panel.root.classList.add('vie-match-panel');
    panel.root.setAttribute('role', 'alertdialog');
    panel.root.setAttribute('aria-modal', 'true');
    panel.root.setAttribute('aria-label', TITLE);
    const mine = slots(check.players[0], 'mine');
    const foes = slots(check.players[1], 'foes');
    const teams = make('div', 'vie-match-teams');
    teams.append(mine, make('i', 'vie-match-versus'), foes);
    const count = make('p', 'vie-match-count');
    count.setAttribute('role', 'status');
    const fill = make('i');
    const track = make('div', 'vie-match-time');
    track.append(fill);
    const seconds = make('b', 'vie-match-seconds');
    const hint = make('p', 'vie-match-hint');
    const accept = button('vie-match-button is-green', 'Sẵn sàng', 'vie-match-accept', () => answer(true));
    const decline = button('vie-match-button is-gray', 'Từ chối', 'vie-match-decline', () => answer(false));
    const actions = make('div', 'vie-match-actions');
    actions.append(accept, decline);
    panel.content.append(make('h2', 'vie-match-title', TITLE),
      make('p', 'vie-match-size', `${ranked ? 'Xếp hạng' : EVENTS[event] || 'Đấu thường'} ${size}v${size}`), teams, count, track, seconds, hint, actions);
    overlay.replaceChildren(panel.root);
    overlay.hidden = false;
    open = { id: check.id, size, since: now(), slots: [mine, foes], count, fill, seconds, hint, accept, decline, answered: '', accepted: false };
    lastTick = 0;
    sound('very_happy');
    if (!document.activeElement?.matches?.('input, textarea')) accept.focus?.();
    if (pageTitle === null) pageTitle = document.title;
  }

  function paint(check, left) {
    let accepted = 0;
    for (const [side, team] of check.teams.entries()) {
      for (const [index, on] of team.entries()) {
        open.slots[side].children[index]?.classList.toggle('is-on', on);
        accepted += on ? 1 : 0;
      }
    }
    open.accepted = check.accepted;
    const done = open.answered || (check.accepted ? 'yes' : '');
    setText(open.count, `${accepted}/${open.size * 2} người đã sẵn sàng`);
    setText(open.seconds, String(Math.ceil(left / 1000)));
    open.fill.style.transform = `scaleX(${Math.min(1, left / (check.seconds * 1000)).toFixed(3)})`;
    open.fill.classList.toggle('is-late', left <= 3000);
    setText(open.hint, done === 'yes' ? 'Bạn đã sẵn sàng. Đang chờ người khác…'
      : done === 'no' ? 'Bạn đã từ chối.' : 'Hết giờ mà chưa bấm thì bạn sẽ rời hàng chờ.');
    setText(open.accept, done === 'yes' ? 'Đã sẵn sàng' : 'Sẵn sàng');
    open.accept.disabled = open.decline.disabled = !!done || left <= 0;
    const tick = Math.ceil(left / 1000);
    if (!done && tick > 0 && tick <= 3 && tick !== lastTick) sound('ui_common');
    lastTick = tick;
  }

  function closePanel() {
    open = null;
    overlay.hidden = true;
    overlay.replaceChildren();
  }

  function flashTitle() {
    if (pageTitle === null) return;
    if (open && document.hidden) {
      const title = globalThis.bbLang?.t?.(TITLE) ?? TITLE;
      document.title = Math.floor((now() - open.since) / 1000) % 2 ? pageTitle : title;
      return;
    }
    document.title = pageTitle;
    if (!open) pageTitle = null;
  }

  function sync() {
    const client = getClient();
    const state = client?.state;
    const online = state?.phase === 'ready';
    const phase = state?.play?.phase;
    const rooms = state?.multiplayer;
    const queue = (online && ['lobby', 'room'].includes(phase) && rooms?.queue) || {};
    const age = Math.max(0, now() - (rooms?.receivedAt || now()));
    const check = queue.status === 'reserved' ? queue.check : null;

    if (check) {
      if (open?.id !== check.id) openPanel(check, check.teams[0].length, queue.ranked, queue.entertainment_mode);
      paint(check, Math.max(0, check.remaining_ms - age));
    } else if (open) {
      closePanel();
    }

    const waiting = queue.status === 'waiting';
    // A ranked search that ends without the panel became an ordinary match. Its room comes in a later message.
    started = !waiting && !check && (started || !bar.hidden);
    if (started && rooms?.room) {
      started = false;
      if (wasRanked && rooms.room.phase === 'selecting' && !rooms.room.ranked) say('Trận này không tính điểm xếp hạng.');
    }
    if (waiting) wasRanked = !!queue.ranked;
    bar.hidden = !waiting;
    if (!bar.hidden) {
      const size = queue.team_size;
      const event = queue.entertainment_mode;
      const searching = event ? queue.searching_events?.[event] : queue.searching;
      const people = (queue.ranked ? queue.searching_ranked : searching?.[size]) || queue.party || 1;
      setText(barText, `Đang tìm trận ${queue.ranked ? 'xếp hạng ' : event ? `${EVENTS[event]} ` : ''}${size}v${size} · ${clock((queue.waited_ms || 0) + age)}`);
      setText(barPeople, `${people}/${size * 2} người đang chờ · dự kiến ${queue.expected_ms > 0 ? `khoảng ${clock(queue.expected_ms)}` : 'dưới 4 phút'}`);
      cancel.hidden = queue.captain === false;
      cancel.disabled = sending || !!state.play.busy;
    }

    const notice = online ? rooms?.queue?.notice : null;
    if (notice && notice.id !== noteId) {
      noteId = notice.id;
      say(noteText(notice));
    }
    if (!online || check || now() >= noteUntil) note.hidden = true;
    flashTitle();
  }

  return { sync };
}

function start() {
  const shell = window.__bbShell;
  const stage = shell?.stage;
  if (!stage || !window.__bbNativePanel) return false;
  const voices = new Map();
  const sound = name => {
    // Not through the lobby's own player: that one stays silent in a background tab, where this call matters most.
    const volume = shell.menuAudio?.snapshot().effectiveSfxGain ?? 0.6;
    if (!(volume > 0)) return;
    for (const other of voices.values()) other.pause();
    const voice = voices.get(name) || new Audio(new URL(`../../rez/zh_CN/sound/ui/${name}.mp3`, import.meta.url).href);
    voices.set(name, voice);
    voice.volume = volume;
    voice.currentTime = 0;
    voice.play().catch(() => {});
  };
  const frame = size => window.__bbNativePanel({
    assets: { ...shell.assets.ui.assets, ...shell.assets.panels.assets }, kind: 'box1', state: 'BOTTOM_BAR', ...size,
  });
  const avatar = id => {
    const art = shell.assets.get(shell.assets.chrome?.avatars?.[String(id)]);
    return art ? shell.assets.menuArt(art, '', 'vie-match-avatar') : null;
  };
  const view = createMatchView({ document, stage, getClient: () => window.__bbClient, frame, sound, avatar });
  // Called for every queue message, because timers hardly run in a tab that has been hidden for long.
  window.__bbMatchChanged = view.sync;
  document.addEventListener('visibilitychange', view.sync);
  setInterval(view.sync, 200);
  return true;
}

if (typeof document !== 'undefined' && !start()) {
  const waiting = setInterval(() => { if (start()) clearInterval(waiting); }, 200);
}
