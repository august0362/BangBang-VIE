"""Authenticated GATE adapter for shared rooms and one shared native arena.

The caller owns this object's socket and SQLite connection. RoomHub only
coordinates trusted snapshots; BattleService alone advances and saves live
shared combat. Native packets continue to own client phase transitions.
"""
from copy import deepcopy
import json
import logging
import os
import struct
import time
import uuid

from bangbang.persistence import storage
from bangbang.persistence.roster_policy import ensure_active_selected_tank, is_retired_tank
from bangbang.services import bot_setup_service as bot_setup
from bangbang.services import booster_service as boosters
from bangbang.services import crystal_service as crystals
from bangbang.services import cosmetic_shop_service as cosmetic_shop
from bangbang.services import guild_service as guilds
from bangbang.gameplay.modifiers import guild_combat
from bangbang.services import military_rank, quest_service
from bangbang.services import prebattle_selection
from bangbang.services import ranked_service as ranked_matches
from bangbang.engine.battle_runtime import SUPPORTED_TANKS
from bangbang.services.room_service import HUB, REQUEST, REPLY, RoomError, decode_request, encode_reply
from bangbang.services.room_service import ASSET_READY_ACTIONS
from bangbang.services.multiplayer_battle import service
from bangbang.network.combat_codecs import MAP_PING_REQUEST, SKILL_UPGRADE_REQUEST
from bangbang.services import perf_metrics as perf

log = logging.getLogger(__name__)
INPUT_MESSAGES = frozenset((501, 503, 510, 514, MAP_PING_REQUEST, SKILL_UPGRADE_REQUEST))
LOBBY_REFRESH_S = float(os.environ.get('BB_LOBBY_REFRESH_S', '2.0'))
LOBBY_POLL_S = float(os.environ.get('BB_LOBBY_POLL_S', '0.2'))
ROOM_MESSAGES = frozenset((200, 203, 204, 207, 210, 215, 304, 350, 509, 512, 552,
                           600, 601, 602, 603, 605, 607, 610, 611, 613, 614))


def clean_state(state):
    """Never hand authentication tokens, live arenas or connections to peers."""
    result = {key: deepcopy(value) for key, value in state.items()
              if key not in ('game_token', 'battle', 'multiplayer_players')}
    battle = state.get('battle')
    result['battle'] = ({key: deepcopy(value) for key, value in battle.items()
                         if key != 'actions'} if battle else None)
    return result


class MultiplayerGate:
    def __init__(self, conn, state, db, wire, checkpoint, *, hub=HUB, battles=service):
        self.conn, self.state, self.db, self.wire = conn, state, db, wire
        self.checkpoint, self.hub, self.battles = checkpoint, hub, battles
        self.profile = int(state['char_id'])
        self.generation = None
        self.ready = False
        self.room_id = None
        self.room_revision = None
        self.selection_room = None
        self.selection_key = None
        self.clone_key = None
        self.started_room = None
        self.last_control = self.last_profile = self.last_status = 0.0
        self.last_public = self.last_presence = None
        self.skip_legacy_resume = bool(state.get('multiplayer_room_id'))
        if self.skip_legacy_resume:
            live = self.battles.bind(self.profile, state)
            if not live:
                self._restore_primary()
                # The process-local room cannot survive a server restart.
                state['room'] = state['battle'] = None
                state.pop('multiplayer_room_id', None)
                state.pop('multiplayer_object_id', None)
                self.checkpoint()

    def mark_ready(self):
        self.ready = True
        return self.skip_legacy_resume

    @property
    def enabled(self):
        return self.generation is not None

    @property
    def managed(self):
        return bool(self.state.get('multiplayer_room_id'))

    def _send(self, packets):
        data = b''.join(self.wire._frame(mid, body) for mid, body in packets)
        if data:
            self.conn.sendall(data)

    def _tip(self, mid, error):
        self._send([cosmetic_shop.tip(mid, str(error))])

    def _public(self, state=None):
        s = self.state if state is None else state
        return dict(name=s['name'], level=s['level'], avatar_id=s.get('avatar', 0),
                    decorate_id=s.get('decorate_id', 0), military_star=s.get('military_star', 0),
                    honor_id=s.get('honor_id', 0), honor_name=s.get('honor_name', ''),
                    tank_id=s['tank_id'], tank_level=s['tank_level'], external_id=s.get('tank_ext', 0))

    def _private(self, state=None):
        s, w = self.state if state is None else state, self.wire
        pb = w.serialize_player_brief(acct_id=self.profile, char_uuid=s['char_uuid'],
            name=s['name'], level=s['level'], sex=s.get('sex', 1), vip_level=s['vip_level'],
            avatar=s.get('avatar', 0), decorate_id=s.get('decorate_id', 0),
            military_star=s.get('military_star', 0), elo=s.get('elo', 1000),
            elo_section=s.get('elo_section', 1), pre_elo_section=s.get('pre_elo_section', 1),
            booster_attack=s.get('booster_attack', 0))
        ob = w.serialize_other_brief(tank_id=s['tank_id'], tank_level=s['tank_level'],
            tank_external=s.get('tank_ext', 0), halo_id=s.get('halo_id', 0),
            skin_frame_type=s.get('skin_frame_type', 0), honor_id=s.get('honor_id', 0),
            command_skill=guild_combat.command(s.get('guild_build', {})),
            **boosters.other_brief(s, self.db))
        return dict(state=clean_state(s), player_brief=pb, other_brief=ob)

    def _presence(self):
        return 'busy' if self.state.get('room') and not self.managed else 'lobby'

    def _register(self):
        if self.enabled:
            return
        started = time.perf_counter()
        self._freeze_build()
        self.state['honor_id'], self.state['honor_name'] = quest_service.shown_honor(self.db, self.profile)
        build_done = time.perf_counter()
        self.generation = self.hub.register(self.profile, self._public(), self._private(), self._presence())
        self.conn.settimeout(.1)
        self.last_profile = 0
        perf.observe('gate.register_ms', (time.perf_counter() - started) * 1000)
        perf.observe('gate.freeze_build_ms', (build_done - started) * 1000)

    def _refresh_profile(self, *, freeze=False):
        started = time.perf_counter()
        if freeze:
            self._freeze_build()
            freeze_done = time.perf_counter()
        else:
            freeze_done = started
        self.state['honor_id'], self.state['honor_name'] = quest_service.shown_honor(self.db, self.profile)
        private = self._private()
        private_done = time.perf_counter()
        self.hub.update_peer(self.profile, self.generation, public=self._public(),
                             private=private, status=self._presence())
        self.last_profile = time.monotonic()
        done = time.perf_counter()
        perf.observe('gate.refresh_profile_ms', (done - started) * 1000)
        perf.observe('gate.private_ms', (private_done - freeze_done) * 1000)
        perf.observe('gate.update_peer_ms', (done - private_done) * 1000)

    def _freeze_build(self, state=None):
        """Read only this authenticated profile on its GATE-owned connection."""
        s = self.state if state is None else state
        s['guild_build'] = guilds.battle_build(self.db)
        s['booster_build'] = boosters.battle_build(self.db, s.get('room') or {})
        tank_uuid = s.get('match_tank_uuid') or s.get('selected_tank_uuid')
        active_records = storage.garage()
        if not tank_uuid or not any(r['uuid'] == tank_uuid for r in active_records):
            chosen = ensure_active_selected_tank(s, active_records)
            tank_uuid = chosen['uuid'] if chosen is not None else ''
        s['crystal_build'] = crystals.battle_build(self.db, tank_uuid) if tank_uuid else {}
        s['military_star'] = military_rank.stars(self.db)
        s['military_build'] = military_rank.build(s['military_star'])

    def _restore_primary(self):
        prebattle_selection.restore_primary(self.state, storage.garage())

    def _room(self):
        return self.hub.room_for(self.profile, self.generation)

    def _apply_room(self, room):
        member = next(m for m in room['members'] if m['profile_id'] == self.profile)
        seat = next(s for s in room['seats'] if s['account_id'] == self.profile)
        config = deepcopy(room['config'])
        team_size = room.get('team_size', config.get('team_size', 5))
        config.update(room_id=room['room_id'], camp=member['camp'], ready=int(seat['ready']),
                      owner_id=room['owner_id'], multiplayer=True, state=int(room['phase'] != 'waiting'),
                      team_size=team_size, max_num=team_size * 2, min_num=2, ob_num=0)
        self.state.update(room=config, bots=deepcopy(room['bots']),
                          multiplayer_room_id=room['room_id'], multiplayer_object_id=member['object_id'])
        self.room_id = room['room_id']

    def _briefs(self, room):
        w = self.wire
        rows = []
        for member in room['members']:
            private = member['private']
            frozen = private['state']
            cb = w.serialize_char_brief(private['player_brief'], private['other_brief'], camp=member['camp'],
                buff_vec=[v['skill'] for k, v in frozen.get('guild_build', {}).items() if k != '1'])
            seat = next(s for s in room['seats'] if s['account_id'] == member['account_id'])
            rows.append((member['object_id'], cb, w.serialize_room_char_brief(cb, ready=int(seat['ready']))))
        from bangbang.services import starter_profile
        default_bot_char_lvl = starter_profile.default_bot_char_level(self.db)
        for bot in room['bots']:
            pb = w.serialize_player_brief(acct_id=bot['acct_id'], char_uuid=bot['char_uuid'],
                name=bot['name'], level=bot.get('level', default_bot_char_lvl), vip_level=bot.get('vip_level', 0),
                avatar=bot.get('avatar', 0), decorate_id=bot.get('decorate_id', 0),
                military_star=bot.get('military_star', 0),
                elo=bot.get('elo', 1000), elo_section=bot.get('elo_section', 1),
                pre_elo_section=bot.get('pre_elo_section', 1))
            ob = w.serialize_other_brief(tank_id=bot['tank_id'], tank_level=bot['tank_level'],
                tank_external=bot.get('tank_ext', 0), halo_id=bot.get('halo_id', 0),
                skin_frame_type=1, honor_id=0, command_skill=guild_combat.command(bot.get('guild', {})))
            cb = w.serialize_char_brief(pb, ob, camp=bot['camp'],
                buff_vec=[v['skill'] for k, v in bot.get('guild', {}).items() if k != '1'])
            rows.append((bot['object_id'], cb, w.serialize_room_char_brief(cb, ready=1)))
        rows.sort(key=lambda row: row[0])
        return [r[1] for r in rows], [r[2] for r in rows]

    def _send_room(self, room):
        self._apply_room(room)
        _, rcbs = self._briefs(room)
        r = self.state['room']
        self.conn.sendall(self.wire.make_enter_room_ok(room_id=room['room_id'], create_id=room['owner_id'],
            max_num=r.get('max_num', r.get('team_size', 5) * 2), min_num=2, ob_num=0, name=r['name'], room_type=r['room_type'], mode=r['mode'],
            char_vec=rcbs, room_config=self.wire.serialize_room_config(r['map_id'])))
        self.room_revision = room['revision']

    def _first_tank(self, staged):
        """Enter with the primary tank. Where a team may not repeat tanks, take the first free one."""
        others = iter([r for r in storage.garage() if r.get('cont_type', 0) == 0 and r['tank_id'] in SUPPORTED_TANKS
                       and r['tank_id'] != staged['tank_id'] and not is_retired_tank(r['tank_id'])])
        while True:
            try:
                return self.hub.select(self.profile, self.generation,
                                       public=self._public(staged), private=self._private(staged))
            except RoomError as exc:
                record = next(others, None) if exc.code == 'duplicate_tank' else None
                if record is None:
                    raise
            prebattle_selection.use_tank(staged, record)
            staged['match_tank_uuid'] = record['uuid']
            self._freeze_build(staged)

    def _wear_clone(self, room):
        """Once the tank of Đấu Nhân Bản is settled, use this player's own one of it, with their skin."""
        tanks = room['config'].get('clone_tanks')
        if not tanks or self.clone_key == room['selection_id']:
            return room
        self.clone_key = room['selection_id']
        member = next(m for m in room['members'] if m['profile_id'] == self.profile)
        tank = int(tanks[str(member['camp'])])
        record = next((r for r in storage.garage() if r['tank_id'] == tank and r.get('cont_type', 0) == 0), None)
        if record is None:  # Not owned: everyone still gets to play it, in its first look.
            self.state.update(tank_id=tank, tank_ext=member['private']['state'].get('tank_ext', 0))
            return room
        staged = clean_state(self.state)
        prebattle_selection.use_tank(staged, record)
        staged['match_tank_uuid'] = record['uuid']
        self._freeze_build(staged)
        try:
            self.hub.select(self.profile, self.generation, public=self._public(staged), private=self._private(staged),
                            appearance=True)
        except RoomError as exc:
            if exc.code not in ('selection_locked', 'not_in_room'):
                raise
            return room
        self.state.update(staged)
        return self._room() or room

    def _send_selection(self, room):
        self._apply_room(room)
        member = next(m for m in room['members'] if m['profile_id'] == self.profile)
        if self.selection_room != room['room_id'] or self.selection_key != room['selection_id']:
            # A reconnect keeps the already selected/locked tank and deadline.
            saved = member['private']['state']
            if (saved.get('tank_selection') and saved.get('multiplayer_room_id') == room['room_id']
                    and saved['tank_selection'].get('shared_selection_id') == room['selection_id']):
                for key in ('tank_id', 'tank_level', 'tank_strength', 'tank_ext', 'halo_id', 'skin_frame_type',
                            'match_tank_uuid', 'tank_selection', 'guild_build', 'booster_build',
                            'crystal_build', 'military_build', 'military_star'):
                    if key in saved:
                        self.state[key] = deepcopy(saved[key])
            else:
                staged = clean_state(self.state)
                prebattle_selection.begin(staged, storage.garage())
                staged['tank_selection']['shared_selection_id'] = room['selection_id']
                self._freeze_build(staged)
                if room['selection_remaining_ms'] > 0 and self.profile not in room['locked_ids']:
                    try:
                        self._first_tank(staged)
                    except RoomError as exc:
                        if exc.code not in ('selection_locked', 'not_in_room'):
                            raise
                    else:
                        self.state.update(staged)
                    room = self._room()
                    if room is None or room['phase'] != 'selecting':
                        return
            self.selection_room = room['room_id']
            self.selection_key = room['selection_id']
        room = self._wear_clone(room)
        self.state['tank_selection'] = {'remaining': room['selection_remaining_ms'] / 1000,
                                        'shared_selection_id': room['selection_id']}
        cbs, _ = self._briefs(room)
        locks = list(room['locked_ids']) + [b['acct_id'] for b in room['bots']]
        self._send([(1721, prebattle_selection.pair_payload(self.state, cbs, locks))])
        self.room_revision = room['revision']

    def _selection_update(self, room, account, locked=False):
        member = next((m for m in room['members'] if m['profile_id'] == account), None)
        if not member:
            return
        private = member['private']
        s, ob = private['state'], private['other_brief']
        self.conn.sendall(self.wire.make_room_char_change(private['player_brief'], ob))
        packets = [(1727, prebattle_selection.selected_payload(account, s['tank_id'],
            struct.unpack_from('<I', ob, 25)[0], s.get('skin_frame_type', 0),
            guild_combat.command(s.get('guild_build', {}))))]
        if locked:
            packets.append((1728, struct.pack('<III', account, s['tank_id'], 0)))
        self._send(packets)

    def selection_seconds(self, selection_id):
        active = self._room()
        if (not active or active['phase'] != 'selecting' or active['start_claimed']
                or active['selection_id'] != selection_id):
            return 0
        return active['selection_remaining_ms'] / 1000

    def selection_updated(self):
        if not self.enabled or not self.managed:
            return False
        room = self._room()
        if room and room['phase'] == 'selecting':
            staged = clean_state(self.state)
            self._freeze_build(staged)
            try:
                self.hub.select(self.profile, self.generation, public=self._public(staged), private=self._private(staged),
                                appearance=self.profile in room['locked_ids'])
            except RoomError as exc:
                if exc.code not in ('selection_locked', 'not_in_room'):
                    raise
                member = next((m for m in room['members'] if m['profile_id'] == self.profile), None)
                if member:
                    saved = member['private']['state']
                    for key in ('tank_id', 'tank_level', 'tank_strength', 'tank_ext', 'halo_id', 'skin_frame_type', 'match_tank_uuid'):
                        if key in saved:
                            self.state[key] = deepcopy(saved[key])
            else:
                self.state.update(staged)
        elif room and room['phase'] == 'waiting':
            self._refresh_profile()
        return True

    def _send_start(self, room):
        self._apply_room(room)
        member = next((m for m in room['members'] if m['profile_id'] == self.profile), None)
        if member and (room.get('config') or {}).get('entertainment_mode') == 'clone':
            saved = member['private'].get('state') or {}
            if saved.get('tank_id'):
                self.state['tank_id'] = saved['tank_id']
                self.state['tank_ext'] = saved.get('tank_ext', 0)
        if not self.battles.bind(self.profile, self.state):
            self.hub.detach(self.profile, self.generation, reason='expired')
            self._clear_local(battle_exit=True)
            self._tip(552, 'Trận trước đã đóng. Bạn có thể tạo hoặc vào phòng mới.')
            return
        self.state.pop('tank_selection', None)
        cbs, _ = self._briefs(dict(room, bots=self.state['bots']))
        self.conn.sendall(self.wire.make_start_game(scene_id=self.state['battle']['scene_id'],
            map_id=room['map_id'], room_type=room['room_type'], char_data=cbs, back_data=[], enter_type=0))
        self.started_room = room['room_id']
        self.conn.settimeout(.02)

    def _create_from_request(self, request):
        self._refresh_profile()
        setup = bot_setup.load_setup(self.db)
        if request.get('mode'):
            setup['mode'] = request['mode']
        ent_mode = request.get('entertainment_mode')
        if request.get('team_size'):
            setup['team_size'] = request['team_size']
        setup.update(allies=[], enemies=[])
        if ent_mode == 'happy' and setup.get('mode') not in ('happy_farm', 'happy_christmas'):
            setup['mode'] = 'happy_farm'
        elif ent_mode == 'fireball':
            setup['mode'] = 'fireball_lava'
        if not bot_setup.is_multiplayer_mode(setup['mode']):
            raise ValueError('Bản đồ này chưa hỗ trợ phòng nhiều người.')
        s = clean_state(self.state)
        s['battle'] = None
        s['room'] = dict(room_id=0, camp=1, ready=1, room_type=2, map_id=19, mode=3, state=0)
        bot_setup.configure_room(s, self.db, setup=setup)
        if ent_mode:
            s['room']['entertainment_mode'] = ent_mode
        elif s['room']['map_id'] in (80, 81):
            s['room']['entertainment_mode'] = 'happy'
        elif s['room']['map_id'] == 130:
            s['room']['entertainment_mode'] = 'fireball'
        if request.get('name', '').strip():
            s['room']['name'] = request['name'].strip()[:80]
        return s['room'], s['bots']

    def _create(self, payload=None):
        self._refresh_profile()
        setup = bot_setup.load_setup(self.db)
        if not bot_setup.is_multiplayer_mode(setup['mode']):
            return False
        setup.update(allies=[], enemies=[])
        s = clean_state(self.state)
        s['battle'] = None
        s['room'] = dict(room_id=0, camp=1, ready=1, room_type=2, map_id=19, mode=3, state=0)
        bot_setup.configure_room(s, self.db, setup=setup)
        if payload is not None:
            name, _ = self.wire.characters.read_string(payload, 10)
            if name.strip():
                s['room']['name'] = name.strip()[:80]
        self.hub.create(self.profile, self.generation, s['room'], s['bots'])
        return True

    def _solo_pve_room_change(self, payload):
        """Route native C600 edits back to the solo waiting-room owner.

        The legacy handler validates unlocks and the frozen balance source
        before replacing the room and replying S1700. Shared rooms must never
        take this route, including a stale shared-room marker after disconnect.
        """
        current = self.state.get('room') or {}
        if current.get('room_type') != 4 or not payload or payload[0] != 4:
            return False
        from bangbang.gameplay.modes.pve.pve_catalog import MAPS, resolve_request
        if (self.managed or current.get('map_id') not in MAPS
                or current.get('state', 0) != 0 or self.state.get('battle')
                or self.state.get('tank_selection') or self.started_room):
            raise ValueError('Chỉ đổi màn / độ khó khi đang ở phòng chờ PvE.')
        if len(payload) < 16 or payload[1] != 1:
            raise ValueError('Yêu cầu đổi màn PvE không hợp lệ.')
        _, end = self.wire.characters.read_string(payload, 10)
        if len(payload) != end + 4:
            raise ValueError('Yêu cầu đổi màn PvE không hợp lệ.')
        resolve_request(struct.unpack_from('<I', payload, 2)[0])
        return True

    def _add_bot(self, request):
        room = self._room()
        if room is None:
            return None
        setup = bot_setup.default_setup(self.db)
        setup.update(allies=[], enemies=[1],
                     bot_guild=room['config'].get('bot_guild', False),
                     bot_crystals=room['config'].get('bot_crystals', False),
                     bot_military=room['config'].get('bot_military', False))
        bot = bot_setup.make_roster(setup)[0]
        bot['camp'] = request['camp']
        return bot

    def _primary_tank(self, payload):
        """Change an owned lobby tank without editing the authoritative bots."""
        tank_uuid, end = self.wire.characters.read_string(payload, 0)
        if any(payload[end:]):
            raise ValueError('Yêu cầu chọn xe không hợp lệ.')
        record = next((r for r in storage.garage() if r['uuid'] == tank_uuid and r.get('cont_type', 0) == 0), None)
        if record is None or is_retired_tank(record['tank_id']) or record['tank_id'] not in SUPPORTED_TANKS:
            raise ValueError('Hãy chọn xe đang sở hữu trong kho.')
        old_flags = {r['uuid']: r['ext_flag'] for r in self.wire.garage_for_state(self.state)}
        staged = clean_state(self.state)
        staged.pop('tank_selection', None)
        staged.pop('match_tank_uuid', None)
        staged['selected_tank_uuid'] = record['uuid']
        prebattle_selection.use_tank(staged, record)
        self._freeze_build(staged)
        self.hub.update_waiting_player(self.profile, self.generation,
            public=self._public(staged), private=self._private(staged))
        # Persist only the primary choice, never the local copy of a shared
        # room/battle. A concurrent start has already frozen this same trusted
        # choice under the RoomHub lock before its worker checkpoint.
        fields = ('tank_id', 'tank_level', 'tank_strength', 'tank_ext', 'halo_id', 'skin_frame_type')
        try:
            self.db.execute('BEGIN IMMEDIATE')
            stored = self.db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.profile,)).fetchone()
            if stored is None:
                raise ValueError('Không tìm thấy dữ liệu nhân vật.')
            durable = json.loads(stored[0])
            durable['selected_tank_uuid'] = record['uuid']
            if not durable.get('multiplayer_room_id'):
                durable.update({k: staged[k] for k in fields if k in staged})
            self.db.execute('UPDATE worlds SET state=?,updated_ms=? WHERE profile_id=?',
                (json.dumps(durable, ensure_ascii=False, separators=(',', ':')), time.time_ns()//1000000, self.profile))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        self.state.update(staged)
        changed = [r for r in self.wire.garage_for_state(self.state) if r['ext_flag'] != old_flags[r['uuid']]]
        changed.sort(key=lambda r: bool(r['ext_flag'] & 2))
        self._send([(1151, self.wire.tank_instance_payload(r)+b'\x08') for r in changed])

    def _bot_match(self):
        """Room and bots for a captain who stops waiting: same size and map, their own bot settings."""
        party = self.hub.waiting_party(self.profile)
        config, _ = self._create_from_request(party)
        size = party['team_size']
        setup = dict(bot_setup.load_setup(self.db), mode=config['mode_key'], team_size=size,
                     allies=[1] * (size - 1), enemies=[1] * size)
        return config, bot_setup.make_roster(setup, player_tank=self.state['tank_id'])

    def _rank_group(self, group):
        try:
            return self.hub.create_match(group['reservation_id'])
        except Exception:
            self.hub.release_rank_group(group['reservation_id'])
            raise

    def _start_claim(self, claim):
        room = self.hub.room_data(claim['room_id'])
        if room is None:
            return
        started = None
        try:
            room = self.hub.prepare_battle(claim['room_id'], claim['claim_id'])
            humans = {}
            for member in room['members']:
                state = deepcopy(member['private']['state'])
                config = deepcopy(room['config'])
                config.update(camp=member['camp'], owner_id=room['owner_id'])
                state.update(room=config, multiplayer_room_id=room['room_id'],
                             multiplayer_object_id=member['object_id'])
                state.pop('tank_selection', None)
                humans[member['profile_id']] = state
            config = dict(room['config'], owner_id=room['owner_id'])
            started = self.battles.start(room['room_id'], config, humans, room['bots'])
            for member in room['members']:
                if not member['connected']:
                    self.battles.disconnect(member['profile_id'])
            self.hub.start_battle(room['room_id'], claim['claim_id'])
        except Exception:
            if started is not None:
                self.battles.abort_start(room['room_id'], started['match_uuid'])
            self.hub.release_selection_claim(room['room_id'], claim['claim_id'])
            self.hub.close_room(room['room_id'], reason='start_failed')
            raise

    def _clear_local(self, *, battle_exit=False, reason='left', actor=None):
        old_scene = (self.state.get('battle') or {}).get('scene_id', self.room_id or 0)
        self._restore_primary()
        self.state['room'] = self.state['battle'] = None
        self.state.pop('multiplayer_room_id', None)
        self.state.pop('multiplayer_object_id', None)
        self.room_id = self.room_revision = self.selection_room = self.started_room = None
        self.selection_key = None
        self.conn.settimeout(.1)
        self.checkpoint()
        if battle_exit:
            self._send([(1707, struct.pack('<IIIII', 0, old_scene, self.profile, 2, 0))]
                       + ranked_matches.update_packets(self.state) + [(1017, b'')])
        else:
            self.conn.sendall(self.wire.make_room_op(20 if reason == 'kicked' else 1,
                                actor or self.profile, self.profile))
            self._send([(1017, b'')])
        self._refresh_profile()

    def _leave(self):
        room = self._room()
        if room is None:
            return
        was_battle = (room['phase'] == 'battle' or bool(self.started_room)
                      or bool((self.state.get('battle') or {}).get('shared')))
        if was_battle:
            status = self.battles.status(self.profile)
            finished = bool(status and status['finished'])
            if not finished and room.get('battle_human_count', room['human_count']) > 1:
                raise ValueError('Trận có người chơi khác. Hãy chờ trận kết thúc.')
            projected = self.battles.leave(self.profile, forfeit=bool(status and not finished))
            if projected:
                self.state.update(projected)
        self.hub.detach(self.profile, self.generation)
        self._clear_local(battle_exit=was_battle)

    def poll(self, *, force=False):
        if not self.enabled:
            return
        now = time.monotonic()
        if self.started_room:
            packets = self.battles.drain_presented(self.profile)
            if packets:
                self._send(packets)
            if now - self.last_status >= 1:
                self.last_status = now
                status = self.battles.published_status(self.profile)
                if status is None:
                    self.hub.detach(self.profile, self.generation, reason='expired')
                    self._clear_local(battle_exit=True)
                if status and status['finished']:
                    projected = self.battles.snapshot_state(self.profile)
                    if projected:
                        self.state.update(projected)
                if status and status['error']:
                    self._tip(552, 'Lỗi xử lý phòng: ' + status['error'])
        if not force and now - self.last_control < LOBBY_POLL_S:
            return
        self.last_control = now
        if now - self.last_profile >= LOBBY_REFRESH_S and not self.started_room:
            self._refresh_profile()
        groups = self.hub.claim_rank_groups(self.profile, self.generation)
        for group in groups:
            try:
                self._rank_group(group)
            except Exception as exc:
                log.exception('Cannot match ranked profiles for %s', self.profile)
                self._tip(REQUEST, exc)
        if self.hub.bots_due(self.profile, self.generation):
            try:
                self.hub.rank_bots(self.profile, self.generation, *self._bot_match(), others=True)
            except RoomError:
                pass  # Another player of the same queue took this one along a moment ago.
            except Exception as exc:
                log.exception('Cannot fill the match of %s with bots', self.profile)
                self._tip(REQUEST, exc)
        events = self.hub.drain(self.profile, self.generation)
        if self.started_room and not events and not force:
            return  # Combat packets do not require a room/private-state copy.
        room = self._room()
        if room is None:
            if self.managed:
                left = next((e for e in events if e['kind'] == 'room_left'), {})
                self._clear_local(reason=left.get('reason', 'left'), actor=left.get('actor_id'))
        elif room['phase'] == 'waiting' and not self.started_room:
            if self.selection_room:
                self._restore_primary()
                self.state['battle'] = None
                self.selection_room = None
                self.selection_key = None
                self._send([(1017, b'')])
            if force or self.room_revision != room['revision']:
                self._send_room(room)
        elif room['phase'] == 'selecting':
            if (self.selection_room != room['room_id'] or self.selection_key != room['selection_id']
                    or any(e['kind'] in ('resync_required', 'selection_all_locked') for e in events)):
                self._send_selection(room)
                room = self._room()
            for event in events:
                if room and room['phase'] == 'selecting' and event['kind'] == 'selection_changed':
                    self._selection_update(room, event['account_id'], event['locked'])
            for claim in self.hub.claim_selection_starts(self.profile, self.generation):
                try:
                    self._start_claim(claim)
                except Exception as exc:
                    log.exception('Cannot start shared room %s', claim['room_id'])
                    self._tip(552, exc)
            room = self._room()
        if room and room['phase'] == 'battle' and self.started_room != room['room_id']:
            self._send_start(room)
        for event in events:
            if event['kind'] == 'peer_grace_expired' and self.started_room:
                # The hub emits once. Runtime settlement and detach are idempotent.
                self.battles.leave(event['account_id'], forfeit=True)
                self.hub.detach(event['account_id'], reason='disconnected')
        if events or force:
            self._send([(REPLY, encode_reply(self.hub.snapshot(self.profile, self.generation, action='changed')))])

    def handle(self, mid, payload):
        if mid == REQUEST:
            if not self.ready:
                return True
            action = None
            try:
                request = decode_request(payload)
                action = request['action']
                self._register()
                if action in ('rank_queue', 'rank_party') and self.state.get('room') is None:
                    with storage.connection(write=True) as opened:
                        self.state.update(ranked_matches.brief(opened, self.profile))
                if action not in ('asset_progress', 'match_chat'):
                    self._refresh_profile(freeze=action == 'rank_queue')
                bot = self._add_bot(request) if action == 'add_bot' else None
                cfg, bots = (self._create_from_request(request) if action == 'create'
                             else self._bot_match() if action == 'rank_bots' else (None, None))
                reply = self.hub.command(self.profile, self.generation, request, config=cfg, bots=bots, bot=bot)
                # Readiness is a fire-and-forget side channel: the existing
                # client parser only accepts the legacy rooms-v1 action set, so
                # never echo asset_hello/battle_ready as a REPLY. State is
                # delivered through the normal polled snapshots instead.
                if action == 'asset_progress':
                    return True  # The next poll batches progress events for all peers.
                if action not in ASSET_READY_ACTIONS:
                    self._send([(REPLY, encode_reply(reply))])
                self.poll(force=True)
            except (ValueError, KeyError) as exc:
                if action in ASSET_READY_ACTIONS:
                    self.poll(force=True)
                else:
                    self._tip(REQUEST, exc)
            return True
        if not self.enabled:
            return False
        if mid in INPUT_MESSAGES:
            if self.started_room:
                self.battles.submit_input(self.profile, mid, payload)
                return True
            return self.managed
        if mid not in ROOM_MESSAGES:
            return False  # Heartbeats/economy/login never clone the room roster.
        room = self._room()
        try:
            if mid == 607:
                rooms = [self.wire.serialize_room_info(room_id=r['room_id'], num=r['human_count'] + r['bot_count'],
                    max_num=r.get('team_size', 5) * 2, map_id=r['map_id'], mode=r['mode'], state=0, is_validate=1,
                    room_type=r['room_type'], name=r['name']) for r in self.hub.list_rooms()]
                self.conn.sendall(self.wire.make_hall_display_list(rooms=rooms))
                return True
            if mid in (304, 350, 600, 601, 610) and room is None:
                self._refresh_profile()
                queue = self.hub.snapshot(self.profile, self.generation)['queue']
                if queue['active'] and not (mid == 610 and payload == b'\x09'):
                    raise ValueError('Hủy tìm rank trước khi vào phòng khác.')
            if mid in (304, 350) and room:
                raise ValueError('Hãy rời phòng hiện tại trước khi chọn chế độ khác.')
            if mid == 600:
                if room:
                    raise ValueError('Hãy rời phòng hiện tại trước khi tạo phòng mới.')
                if self.state.get('room'):
                    if self._solo_pve_room_change(payload):
                        return False
                    raise ValueError('Hãy rời phòng hiện tại trước khi tạo phòng mới.')
                if len(payload) < 6:
                    raise ValueError('Yêu cầu tạo phòng không hợp lệ.')
                if payload[0] == 4 or struct.unpack_from('<I', payload, 2)[0] >= 200:
                    return False
                if not self._create(payload):
                    return False
            elif mid == 601:
                if len(payload) != 18:
                    raise ValueError('Yêu cầu vào phòng không hợp lệ.')
                code = struct.unpack_from('<I', payload)[0]
                if code:
                    self.hub.join(self.profile, self.generation, str(code))
                else:
                    eligible = [r for r in self.hub.list_rooms() if r['human_count'] + r['bot_count'] < r.get('team_size', 5) * 2]
                    joined = False
                    for candidate in eligible:
                        try:
                            self.hub.join(self.profile, self.generation, candidate['code'])
                            joined = True
                            break
                        except RoomError as exc:
                            if exc.code not in ('room_full', 'room_missing', 'room_started'):
                                raise
                    if not joined and not self._create():
                        return False
            elif mid == 610:
                if payload == b'\x09':
                    if self.state.get('room') is None:
                        with storage.connection(write=True) as opened:
                            self.state.update(ranked_matches.brief(opened, self.profile))
                    self._refresh_profile(freeze=True)
                    self.hub.request_rank(self.profile, self.generation)
                elif room and room['rank_party']:
                    self.hub.enqueue_rank(self.profile, self.generation)
                elif room:
                    self.hub.begin_selection(self.profile, self.generation)
                elif self.state.get('room'):
                    return False
                else:
                    if not self._create():
                        return False
                    self.hub.begin_selection(self.profile, self.generation)
            elif room is None:
                return False
            elif mid == 200:
                if room['phase'] != 'waiting':
                    raise ValueError('Hãy chọn xe trong màn chọn trước trận.')
                self._primary_tank(payload)
            elif mid == 602:
                op, target = struct.unpack('<BI', payload)
                if target not in (0, self.profile):
                    raise ValueError('Thao tác không thuộc nhân vật hiện tại.')
                if op == 1:
                    self._leave()
                elif op == 24:
                    if room['rank_party']:
                        self.hub.enqueue_rank(self.profile, self.generation)
                    else:
                        self.hub.begin_selection(self.profile, self.generation)
                else:
                    values = dict(v=1, request_id=uuid.uuid4().hex)
                    if op in (2, 3):
                        values.update(action='ready', ready=op == 2)
                    elif op == 4:
                        camp = next(m['camp'] for m in room['members'] if m['profile_id'] == self.profile)
                        values.update(action='team', camp=3-camp, revision=room['revision'])
                    else:
                        raise ValueError('Thao tác phòng chưa được hỗ trợ.')
                    reply = self.hub.command(self.profile, self.generation, values)
                    if not reply['ok']:
                        raise ValueError(reply['error']['message'])
            elif mid == 215:
                if (room['phase'] != 'selecting' or self.profile in room['locked_ids']
                        or room['start_claimed'] or room['selection_remaining_ms'] <= 0):
                    raise ValueError('Lượt chọn xe đã được khóa.')
                staged = clean_state(self.state)
                record = prebattle_selection.select(staged, payload, storage.garage(), SUPPORTED_TANKS)
                if record:
                    self._freeze_build(staged)
                    self.hub.select(self.profile, self.generation, public=self._public(staged), private=self._private(staged))
                    self.state.update(staged)
            elif mid == 614:
                if len(payload) != 4 or struct.unpack('<I', payload)[0] != room['room_id']:
                    raise ValueError('Mã phòng chọn xe không khớp.')
                self.hub.lock(self.profile, self.generation)
                self._send([(1728, struct.pack('<III', self.profile, self.state['tank_id'], 0))])
            elif mid == 611:
                if room['phase'] == 'selecting':
                    self._leave()
            elif mid == 605:
                scene, account, delay, progress = struct.unpack('<IIII', payload)
                if account != self.profile or scene != (self.state.get('battle') or {}).get('scene_id'):
                    raise ValueError('Tiến trình tải không thuộc trận hiện tại.')
                self.battles.loaded(self.profile, progress)
            elif mid == 552:
                if len(payload) != 4 or struct.unpack('<I', payload)[0] != (self.state.get('battle') or {}).get('scene_id'):
                    raise ValueError('Trận không còn hợp lệ.')
                packets = self.battles.entry(self.profile)
                self._send(self.battles.present(self.profile, packets))
                self.state['battle'].update(loaded=100, entered=True)
            elif mid in (509, 512, 613):
                if self.started_room:
                    status = self.battles.status(self.profile)
                    if mid == 613 and (not status or not status['finished']):
                        return True
                    if mid != 613 and (not status or len(payload) < 4 or struct.unpack_from('<I', payload)[0] != status['scene_id']):
                        raise ValueError('Mã trận cần rời không khớp.')
                    if mid == 512 and len(payload) == 5:
                        self.battles.surrender(self.profile, status['scene_id'], payload[4])
                        self.poll(force=True)
                        return True
                    self._leave()
                elif room['phase'] == 'selecting':
                    self._leave()
            elif mid == 603:
                self.conn.sendall(self.wire.make_room_map(room['map_id']))
            elif (mid == 207 and room['phase'] == 'selecting'
                    and (room['start_claimed'] or room['selection_remaining_ms'] <= 0)):
                raise ValueError('Đã hết thời gian chọn; hãy đợi trận tiếp theo để đổi skin.')
            elif (mid in (203, 204, 210) and room['phase'] == 'selecting'
                    and (self.profile in room['locked_ids'] or room['start_claimed'] or room['selection_remaining_ms'] <= 0)):
                raise ValueError('Đã chốt xe; hãy đợi trận tiếp theo để thay trang bị.')
            else:
                return False
            self.poll(force=True)
        except (ValueError, KeyError, StopIteration, struct.error) as exc:
            self._tip(mid, str(exc) or 'Thao tác phòng không hợp lệ.')
        return True

    def disconnect(self):
        try:
            if self.managed or self.started_room or (self.state.get('battle') or {}).get('shared'):
                self.battles.disconnect(self.profile)
        finally:
            if self.enabled:
                self.hub.unregister(self.profile, self.generation)
