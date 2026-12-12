"""Provisional M12.1 tuning for Songoku's five in-match forms."""
from decimal import Decimal as D

TANK_ID = 10000042
BASIC = 316100
PASSIVE = 316101
TELEPORT = 316201
BEAM = 316301
EVOLUTION = 316401
BURST = 316402
KI_TEMPLATES = (BASIC, 316104, 316105, 316106, 316107)
FORM_AURAS = (None, 316311, 316312, 316313, 316314)
MUZZLE_DISTANCE = {273: 31, 274: 57, 275: 58}
SSJ4_IMPACT_VISUAL_SCALE = 1.63

# Songoku Rework part 2: every per-form tuning value, indexed by stage (Base, SSJ1..SSJ4).
# Evolution bonuses are permanent for the match; only the current form's values apply.
EVOLUTION_SECONDS = (0, 15, 35, 60, 90)
PASSIVE_RADII = (336, 360, 384, 408, 432)
MOVE_SPEED_BONUS = (D("0"), D(".05"), D(".10"), D(".15"), D(".20"))
ARMOR_BONUS = (D("0"), D(".10"), D(".20"), D(".30"), D(".40"))  # Physical and energy armor.
OUT_OF_COMBAT_REGEN = (D(".005"), D(".0075"), D(".01"), D(".0125"), D(".015"))  # Max HP per second.
KI_DAMAGE = (D(".90"), D(".92"), D(".94"), D(".96"), D("1.00"))  # Basic attack EATK ratio.
TELEPORT_RANGES = (336, 360, 384, 408, 432)
TELEPORT_DAMAGE = (D("1.20"), D("1.40"), D("1.60"), D("1.80"), D("2.00"))
TELEPORT_WINDUPS = (600, 500, 400, 300, 200)
BEAM_DAMAGE = (D("2.10"), D("2.35"), D("2.65"), D("3.00"), D("4.20"))  # Kamehameha total EATK.

# Stage | elapsed seconds | battle level | beam width, range, EATK | Ki scale, EATK | charge ms, beam ms.
FORMS = tuple(
    (seconds, level, width, reach, BEAM_DAMAGE[stage], scale, KI_DAMAGE[stage], charge_ms, beam_ms)
    for stage, (seconds, level, width, reach, scale, charge_ms, beam_ms) in enumerate((
        (EVOLUTION_SECONDS[0], 1, 72, 480, 1.00, 650, 800),
        (EVOLUTION_SECONDS[1], 2, 96, 528, 1.12, 550, 1000),
        (EVOLUTION_SECONDS[2], 4, 120, 576, 1.25, 450, 1200),
        (EVOLUTION_SECONDS[3], 6, 144, 624, 1.40, 350, 1400),
        (EVOLUTION_SECONDS[4], 8, 176, 706, 2.20, 250, 1600),
    ))
)
KI_HALF_WIDTH = 14  # 28 visible pixels inside the original 30px PNG.
SSJ4_KI_SPLASH_RADIUS = 144
SSJ4_KI_SPLASH_POWER = D(".60")
TELEPORT_RANGE = TELEPORT_RANGES[-1]  # Largest form range (legacy single-value consumers).
TELEPORT_WINDUP = TELEPORT_WINDUPS[0]
TELEPORT_COOLDOWN = 6000
BEAM_WINDUP = FORMS[0][7]
BEAM_COOLDOWN = 16000
BEAM_TICK_MS = 200
EVOLUTION_LOCKOUT = 1000
BURST_PUSH = 72
BURST_DAMAGE = D(".75")
KI_BURST_COOLDOWN = 5000
KI_BURST_RADII = (168, 192, 216, 240, 264)
KI_BURST_RADIUS = KI_BURST_RADII[0]
KI_BURST_PUSH = 108
KI_BURST_DAMAGE = D(".55")
KI_BURST_WALL_STUN_MS = 800
# Ki Burst shield: 6% max HP per enemy tank hit (max 3 -> 18%), 2.5s, replaced on recast.
KI_BURST_SHIELD = 480111  # Unused generic "元气盾" all-damage shield buff row (no Songoku-specific row exists).
KI_BURST_SHIELD_PER_ENEMY = D(".06")
KI_BURST_SHIELD_MAX_ENEMIES = 3
KI_BURST_SHIELD_MS = 2500
# Ki Burst empowerment ("Bộc Phát Ki"): a short window after every Ki Burst cast.
KI_EMPOWER_MS = 3000
KI_EMPOWER_ATTACK_SPEED = D(".20")
KI_EMPOWER_DAMAGE = D(".10")  # Energy attack.
KI_EMPOWER_HP = D(".08")  # Max HP, current HP percentage kept.
KI_EMPOWER_CC_REDUCTION = D(".25")  # Incoming crowd-control duration.
# Saiyan Rage: per living enemy tank in PASSIVE_RADII[stage], +20% attack speed (buff rows 316131-3) and +5% max HP.
RAGE_MAX_ENEMIES = 3
RAGE_HP_PER_ENEMY = D(".05")
OUT_OF_COMBAT_DELAY_MS = 5000

# Tooltip markup (client parser): #COLOR_rrggbb_text_END# colours a run, #ENTER# breaks a line.
def _c(color: str, text: str) -> str:
    return f"#COLOR_{color}_{text}_END#"


_NL = "#ENTER#"
_NUM = "00ff00"      # Numbers.
_ENERGY = "df84f3"   # Energy damage.
_TAG = "ffd24a"      # Section labels.
_CD = "7fd8ff"       # Cooldown line.
_NOTE = "b9b9b9"     # Small print.


def _num(text: str) -> str:
    return _c(_NUM, text)


def _energy(text: str) -> str:
    return _c(_ENERGY, text)


def _tag(text: str) -> str:
    return _c(_TAG, text)


_FORMS_NOTE = _c(_NOTE, "(Giá trị a→b tăng dần từ dạng Thường đến SSJ4)")

SKILL_TEXT = {
    BASIC: ("Cầu Năng Lượng", _NL.join((
        f"Bắn 1 quả cầu khí gây {_num('90→100%')} {_energy('sát thương năng lượng')}.",
        f"{_tag('• Tiến hóa:')} cầu bay xa hơn và to hơn.",
        f"{_tag('• SSJ4:')} nổ khi trúng, gây {_num('60%')} sát thương cho địch trong bán kính {_num('144')}.",
        _FORMS_NOTE,
    ))),
    PASSIVE: ("Cơn Thịnh Nộ Saiyan", _NL.join((
        f"{_tag('• Mỗi xe địch ở gần')} (bán kính {_num('336→432')}): {_num('+20%')} tốc đánh, {_num('+5%')} máu tối đa."
        f" Tối đa 3 địch ({_num('+60%')} / {_num('+15%')}).",
        f"{_tag('• Nghỉ giao tranh 5 giây:')} hồi {_num('0.5→1.5%')} máu tối đa mỗi giây.",
        f"{_tag('• Mỗi lần tiến hóa (cả trận):')} tốc chạy tới {_num('+20%')}, giáp và giáp năng lượng tới {_num('+40%')}.",
        _FORMS_NOTE,
    ))),
    TELEPORT: ("Dịch Chuyển Tức Thời", _NL.join((
        f"Sau {_num('0.6→0.2 giây')}, dịch chuyển tới xe tăng đang thấy hoặc 1 điểm trong tầm {_num('336→432')}.",
        f"{_tag('• Trúng địch:')} {_num('120→200%')} {_energy('sát thương năng lượng')} + choáng {_num('1 giây')}.",
        f"{_tag('• Mất mục tiêu:')} lướt về điểm đã chọn.",
        _c(_CD, "Hồi chiêu: 6 giây"),
    ))),
    BEAM: ("Kamehameha", _NL.join((
        f"Tụ lực {_num('0.65→0.25 giây')}, rồi bắn tia {_tag('xuyên tường')} trong {_num('0.8→1.6 giây')}.",
        f"{_tag('• Sát thương:')} tổng {_num('210→420%')} {_energy('sát thương năng lượng')}, chia đều mỗi {_num('0.2 giây')}.",
        _c(_CD, "Hồi chiêu: 16 giây"),
    ))),
    EVOLUTION: ("Tiến Hóa Saiyan", _NL.join((
        f"Lên 1 dạng Saiyan, giữ tới hết trận. Mở ở giây {_num('15 / 35 / 60 / 90')} của trận.",
        f"{_tag('• Khi biến hình:')} {_num('75%')} {_energy('sát thương năng lượng')} và đẩy lùi địch xung quanh;"
        f" địch va tường bị choáng {_num('0.8 giây')}.",
        _c(_CD, "Hồi chiêu: không có, chiêu tự mở theo thời gian trận."),
        _c(_NOTE, "Khi chưa tới mốc, nút R dùng Bộc Phát Ki."),
    ))),
    BURST: ("Bộc Phát Ki", _NL.join((
        f"Nổ khí quanh mình (bán kính {_num('168→264')}): {_num('55%')} {_energy('sát thương năng lượng')} và đẩy lùi địch;"
        f" địch va tường bị choáng {_num('0.8 giây')}.",
        f"{_tag('• Khiên:')} {_num('6%')} máu tối đa cho mỗi xe địch trúng (tối đa {_num('18%')}), giữ {_num('2.5 giây')}.",
        f"{_tag('• Cuồng Nộ 3 giây:')} {_num('+20%')} tốc đánh, {_num('+10%')} sát thương, {_num('+8%')} máu tối đa,"
        f" giảm {_num('25%')} thời gian bị khống chế.",
        _c(_CD, "Hồi chiêu: 5 giây"),
    ))),
}


def ki_range(stage: int) -> int:
    from bangbang.persistence.template_repo import table_row_ro
    return int(table_row_ro('SkillTemplate_table.xml', nId=KI_TEMPLATES[stage])['iFlyRange'])


def kit_payload() -> dict:
    return {
        "tankId": TANK_ID, "teleport": TELEPORT, "teleportRange": TELEPORT_RANGE,
        "beamCooldownMs": BEAM_COOLDOWN,
        "space": BEAM, "evolution": EVOLUTION, "burst": BURST,
        "kiTemplates": KI_TEMPLATES, "chargeMs": BEAM_WINDUP,
        "kiSplash": {"template": KI_TEMPLATES[-1], "radius": SSJ4_KI_SPLASH_RADIUS},
        "burstCooldownMs": KI_BURST_COOLDOWN, "burstRadius": KI_BURST_RADIUS,
        "stages": [
            {"seconds": seconds, "level": level, "beamWidth": width, "beamRange": reach,
             "kiScale": scale, "kiRange": ki_range(stage), "chargeMs": charge_ms, "beamMs": beam_ms, "burstRadius": radius,
             "passiveRadius": PASSIVE_RADII[stage], "teleportRange": TELEPORT_RANGES[stage],
             "teleportWindupMs": TELEPORT_WINDUPS[stage]}
            for stage, ((seconds, level, width, reach, _, scale, _, charge_ms, beam_ms), radius)
            in enumerate(zip(FORMS, KI_BURST_RADII, strict=True))
        ],
        "skills": {ident: {"name": name, "description": description}
                   for ident, (name, description) in SKILL_TEXT.items()},
    }


def studio_skill_row(skill_id: int, row: dict, stage: int = 0) -> dict:
    text = SKILL_TEXT.get(skill_id)
    if text is None:
        return row
    result = {**row, "szName": text[0], "szDesc2": text[1]}
    if skill_id == BASIC:
        reach = ki_range(stage)
        result.update(iRange=reach, iSelectRange=reach)
    elif skill_id == BEAM:
        width, reach = FORMS[stage][2:4]
        charge_ms = FORMS[stage][7]
        result.update(iSType=1, iSingTime=charge_ms, iRange=reach, iCoolTime=BEAM_COOLDOWN,
                      iSelectRange=reach, iSRangeType=1, iSRangeParam=width)
    elif skill_id == TELEPORT:
        result.update(iSingTime=TELEPORT_WINDUPS[stage], iRange=TELEPORT_RANGES[stage], iSelectLimit=11)
    elif skill_id == BURST:
        radius = KI_BURST_RADII[stage]
        result.update(iSType=0, iCoolTime=KI_BURST_COOLDOWN, iRange=radius,
                      iSelectRange=radius, iSkillEffectId=0)
    return result
