"""Run with test_tanks.bat or python tools/test_tank_basics.py [tank_id ...]."""
import argparse
import os
import sqlite3
import struct
import sys
import tempfile
import traceback
from contextlib import closing
from datetime import datetime
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUNDAM = 10000019
ALLY_CASTS = {(10000029, 1), (10000031, 10), (10000037, 1), (10000085, 1), (10000085, 2)}
NO_R = 10000045  # Bọt Biển has a passive instead of an active R.


def match(tid, ally=False):
    from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld

    size = 2 if ally else 1
    w = SimulationWorld()
    w.reset(HeadlessMatchConfig(
        map_id=14, team_size=size, camp1_tanks=(tid, GUNDAM)[:size],
        camp2_tanks=(GUNDAM,) * size, disable_map_buffs=True, bot_attacks=False,
    ), seed=44)
    # Keep map collision, but exclude autonomous turrets from HP measurements.
    actors = [w.arena.actors[i] for i in w.rl_actor_ids]
    w.arena.actors = {a.id: a for a in actors}
    player = actors[0]
    target = next(a for a in actors[1:] if (a.camp == player.camp) == ally)
    for a in actors:
        a.pk_safe_until = 0
    player.position, target.position = (396, 420), (492, 420)
    return w, player, target


def cast(w, player, target, slot):
    data = struct.pack("<IIBhh", player.scene_id, target.id, slot, *target.position_at(w.clock.now))
    return w.step({player.id: [(503, data)]}).packets


def walk(w, a, direction):
    data = struct.pack("<HHBI", *a.position_at(w.clock.now), direction, a.scene_id)
    w.step({a.id: [(501, data)]})
    w.step(dt_ms=400)
    return a.position_at(w.clock.now)


def spawn(tid):
    from bangbang.gameplay.tanks.registry import REGISTRY

    w, a, _ = match(tid)
    assert a.info["tank_id"] == tid and isinstance(a, REGISTRY.action_class(tid)), "Sai tank khi vào trận"
    assert a.alive and 0 < a.hp <= a.max_hp and a._speed(w.clock.now) > 0, "Máu hoặc tốc độ không hợp lệ"
    slots = (0, 1, 2) if tid == NO_R else (0, 1, 2, 10)
    for slot in slots:
        assert slot in a.cooldowns, f"Thiếu ô {slot}"
        # Read the packet the client receives, including per-tank overrides.
        skill, key = struct.unpack_from("<IB", a._cooldown(slot)[1])
        assert skill and key == slot, f"Ô {slot} trả về mã chiêu {skill}, ô {key}"
    return f"{a.hp:g} HP"


def movement(tid):
    w, a, _ = match(tid)
    a.position = (492, 420)
    for direction, (dx, dy) in enumerate(((-1,-1), (0,-1), (1,-1), (1,0), (1,1), (0,1), (-1,1), (-1,0))):
        a.position, a.motion = (492, 420), None
        pos = walk(w, a, direction)
        assert pos == (492+24*dx, 420+24*dy), f"Hướng {direction} đến sai vị trí {pos}"
    assert walk(w, a, 8) == pos, "Không dừng lại"
    return "8 hướng"


def wall(tid):
    w, a, _ = match(tid)
    a.position = (708, 300)
    assert w.arena.geometry.can_walk_to(a.position) and not w.arena.geometry.can_walk_to((732, 300)), "Kiểm tra lại tường bản đồ 14"
    assert walk(w, a, 3) == (708, 300), "Đi bộ xuyên tường"


def attack(tid):
    w, a, t = match(tid)
    hp = t.hp
    cast(w, a, t, 0)
    for _ in range(60):
        w.step()
        if t.hp < hp:
            return f"−{hp-t.hp:.1f} HP"
    raise AssertionError("Mục tiêu đứng yên cách 96 đơn vị không mất máu sau 1,2 giây")


def cooldown(tid):
    w, a, t = match(tid)
    cast(w, a, t, 0)
    ready = a.cooldowns[0]
    duration = ready - w.clock.now
    assert duration > 20, "Không bắt đầu hồi đòn"
    packets = cast(w, a, t, 0)
    assert a.cooldowns[0] == ready, "Bắn sớm làm đổi hồi đòn"
    assert not any(mid in (1572, 1579) and body[4] == 0 for mid, body in packets), "Nhận lại đòn khi chưa hồi"
    w.step(dt_ms=ready-w.clock.now)
    cast(w, a, t, 0)
    assert a.cooldowns[0] > w.clock.now, "Không bắn lại được khi hết hồi"
    return f"{duration} ms"


def incoming(tid):
    w, a, t = match(tid)
    if a.is_untargetable():  # Sniper leaves concealment by attacking.
        cast(w, a, t, 0)
        w.step(dt_ms=300)
    hp, shield = a.hp, sum(s.remaining for s in a.shields)
    for _ in range(4):  # Pegasus can block the first shots.
        cast(w, t, a, 0)
        for _ in range(25):
            w.step()
            if a.hp < hp:
                return "Mất máu"
            if sum(s.remaining for s in a.shields) < shield:
                return "Mất khiên"
    raise AssertionError("Bốn đòn của Gundam không làm giảm máu hoặc khiên")


def skill(tid, slot):
    if tid == NO_R and slot == 10:
        return "Không có R"
    ally = (tid, slot) in ALLY_CASTS
    w, a, t = match(tid, ally)
    if tid == 10000062 and slot == 2:
        from bangbang.gameplay.tanks.optimus import RAGE_MAX
        a._resource(RAGE_MAX)
    if tid == 10000112 and slot == 2:
        w.step(dt_ms=10000)  # Chu Du starts with Space sealed.
    before = a._cooldown(slot), a.cooldowns[slot]
    packets = cast(w, a, t, slot)
    for _ in range(25):
        packets.extend(w.step().packets)
    # These modes start their cooldown only after the buff ends.
    buff = {(10000051, 1): 326201, (10000078, 10): 352404, (10000101, 2): 376301}.get((tid, slot))
    if buff:
        assert a.has_buff(buff, w.clock.now), f"Không kích hoạt buff {buff}"
    else:
        assert (a._cooldown(slot), a.cooldowns[slot]) != before, "Không đổi hồi chiêu, số lượt hoặc trạng thái chiêu"
    assert packets, "Không trả sự kiện về client"
    assert 0 <= a.hp <= a.max_hp, "Máu ngoài giới hạn sau khi dùng chiêu"
    return "Đồng đội" if ally else "Đạt"


def respawn(tid):
    w, a, t = match(tid)
    # Isolate the normal death cycle from automatic rescue/second-life skills.
    if hasattr(a, "passive_ready_at"):
        a.passive_ready_at = w.clock.now + 10000
    generation = a.generation
    a.commit_hp(0, w.clock.now)
    assert not a.alive and a.respawn_at > w.clock.now, "Không hẹn hồi sinh"
    hp = t.hp
    cast(w, a, t, 0)
    w.step(dt_ms=a.respawn_at-w.clock.now-1)
    assert not a.alive and t.hp == hp, "Hồi sinh sớm hoặc tấn công khi đã chết"
    w.step(dt_ms=1)
    assert a.alive and a.generation > generation and a.hp == a.max_hp, "Không hồi sinh đầy máu đúng hạn"
    assert w.arena.geometry.can_walk_to(a.position_at(w.clock.now)), "Hồi sinh trong tường"


CHECKS = {
    "Vào trận": spawn, "Di chuyển": movement, "Tường": wall, "Đánh thường": attack,
    "Hồi đòn": cooldown, "Nhận đòn": incoming, "E": lambda tid: skill(tid, 1),
    "Space": lambda tid: skill(tid, 2), "R": lambda tid: skill(tid, 10), "Hồi sinh": respawn,
}


def report(path, rows, passed, failed, skipped):
    headings = "".join(f"<th>{label}</th>" for label in CHECKS)
    path.write_text(f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bang Bang · Kiểm thử tank</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#0c1525;color:#eaf3ff;font:14px 'Segoe UI',sans-serif}}
main{{max-width:1480px;margin:auto;padding:3vw}}h1{{font-size:26px;margin:10px 0}}
header,section{{display:flex;align-items:center;gap:18px;flex-wrap:wrap}}header{{justify-content:space-between}}
small,p{{color:#a6b9d4}}small{{display:block;font-size:12px;font-weight:400;margin-top:3px}}
strong{{font-size:18px}}section{{margin:24px 0 14px}}input{{color:inherit;accent-color:#58daca}}
[type=search]{{background:#16263e;border:1px solid #3f5571;padding:10px 14px;border-radius:8px;width:235px}}
article{{overflow:auto;max-height:70vh;border:1px solid #2b3e58;border-radius:10px}}
table{{border-spacing:0;width:100%;font-variant-numeric:tabular-nums}}
th,td{{text-align:center;padding:10px 12px;white-space:nowrap;border-bottom:1px solid #253650}}
th{{position:sticky;top:0;background:#213452;z-index:2}}tbody th{{top:auto;background:#111e33;z-index:1}}
th:first-child{{text-align:left;left:0}}thead th:first-child{{z-index:3}}
tr:hover td,tr:hover th{{background:#1b2e49}}.ok{{color:#69e0ba}}.skip{{color:#adbcd3}}.fail{{color:#ff929b}}
td.fail{{background:#411f32;white-space:normal;min-width:170px;overflow-wrap:anywhere}}
</style><main><header><div><small>BANG BANG &nbsp; / &nbsp; BẢN ĐỒ 14 &nbsp; · &nbsp; {datetime.now():%d/%m/%Y %H:%M}</small>
<h1>Kiểm thử cơ bản · {len(rows)} tank</h1></div>
<section><strong class=ok>{passed} đạt</strong><strong class=fail>{failed} lỗi</strong>
<span class=skip>{skipped} không áp dụng</span></section></header>
<p>Đánh thường ghi lượng máu Gundam mất ở lần trúng đầu tiên từ khoảng cách 96 đơn vị.
E, Space và R kiểm tra kích hoạt chiêu. Hồi sinh được thử khi nội tại cứu mạng đang hồi.</p>
<section><input id=q type=search placeholder="Tìm tên hoặc ID tank" aria-label="Tìm tank">
<label><input id=errors type=checkbox> Chỉ hiện tank có lỗi</label><small id=total></small></section>
<article><table><thead><tr><th>Tank</th>{headings}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></article></main>
<script>
const q=document.querySelector('#q'), errors=document.querySelector('#errors');
function filterRows(){{
 let n=0;
 for(const row of document.querySelectorAll('tbody tr')){{
  row.hidden=(errors.checked && !row.querySelector('.fail')) ||
    !row.cells[0].textContent.toLowerCase().includes(q.value.trim().toLowerCase());
  if(!row.hidden)n++;
 }}
 document.querySelector('#total').textContent=n+' tank';
}}
q.oninput=errors.onchange=filterRows;filterRows();
</script></html>""", encoding="utf-8")


def run(args):
    from bangbang.gameplay.tanks.registry import REGISTRY

    available = REGISTRY.selectable_tank_ids()
    ids = sorted(set(args.ids) or available)
    if not ids or set(ids) - available:
        raise SystemExit(f"Danh sách tank trống hoặc ID không chọn được: {sorted(set(ids)-available)}")
    passed = failed = skipped = 0
    rows = []
    for index, tid in enumerate(ids, 1):
        name = REGISTRY.get(tid).name
        print(f"[{index}/{len(ids)}] {tid}  {name}", flush=True)
        cells = []
        for label, check in CHECKS.items():
            try:
                detail = check(tid) or "Đạt"
                if detail == "Không có R":
                    kind = "skip"
                    skipped += 1
                else:
                    kind = "ok"
                    passed += 1
            except Exception as error:
                kind = "fail"
                failed += 1
                detail = str(error) or type(error).__name__
                print(f"  LỖI · {label} · {detail}", flush=True)
                traceback.print_exc()
            cells.append(f'<td class="{kind}">{escape(detail)}</td>')
        rows.append(f"<tr><th>{escape(name)}<small>{tid}</small></th>{''.join(cells)}</tr>")
    path = ROOT / ("Bang-Bang-Test-Tank-Selected.html" if args.ids else "Bang-Bang-Test-Tank.html")
    report(path, rows, passed, failed, skipped)
    print(f"{passed} đạt · {failed} lỗi · {skipped} không áp dụng\n{path}")
    if args.open:
        os.startfile(path)
    return int(failed > 0)


def main():
    parser = argparse.ArgumentParser(description="Kiểm thử tank bằng mô phỏng trận đấu cục bộ")
    parser.add_argument("ids", nargs="*", type=int, help="ID tank, bỏ trống để chạy toàn bộ")
    parser.add_argument("--open", action="store_true", help="Mở báo cáo HTML trên Windows")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Cần chạy Python không có tùy chọn -O để bật kiểm tra.")
    sys.path.insert(0, str(ROOT / "server"))
    # Copy a consistent SQLite snapshot, including WAL, before importing the engine.
    with tempfile.TemporaryDirectory(prefix="bb-tank-tests-") as folder:
        db = Path(folder) / "test.sqlite3"
        source = (ROOT / "data/bangbang.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as live, closing(sqlite3.connect(db)) as copy:
            live.backup(copy)
        os.environ["BB_DATABASE"] = str(db)
        from bangbang.persistence.storage import close_cached_connections
        try:
            return run(args)
        finally:
            close_cached_connections()


if __name__ == "__main__":
    sys.exit(main())
