"""Provisional in-match tuning for Luffy's four Gear profiles."""
from dataclasses import dataclass
from decimal import Decimal as D

TANK_ID = 10000046
BASIC = 320100
PASSIVE = 320101
SPACE = 320201
PUNCH = 320301
DASH = 320901
EVOLUTION = 320902
HAKI = 320903
GATLING_HIT = 320904
FORM_MARKERS = (None, 320911, 320912, 320913)
HAKI_MARKERS = (320921, 320922, 320923, 320924)
HAKI_STUN = 320925
GATLING_SLOW = 320927
CHANNEL_MARKER = 320926
BASIC_TEMPLATES = (BASIC, 320931, 320932, 320933)
HAKI_BASICS = (320934, 320935, 320936, 320937)
BASIC_SPLASH_RADIUS = (0, 0, 108, 132)
BASIC_SPLASH_POWER = D('.60')
RECAST_MS = 3000
RUSH_COOLDOWN = 8000
SPACE_COOLDOWN = 25000
GATLING_ENERGY = 100
GATLING_REGEN = 20
GATLING_LIFESTEAL = D('.20')
GATLING_PENETRATION_PER_HIT = D('.04')
GATLING_MAX_PENETRATION = D('.24')
HAKI_MS = 6000
HAKI_COOLDOWN = 18000
# Haki (R activation, not evolution) grants physical lifesteal by current Gear.
HAKI_LIFESTEAL = (D('.05'), D('.10'), D('.15'), D('.20'))
# While Haki is on, every enemy control (stun, root, silence, slow and the other
# movement locks) lands only 30% of the time and lasts 75% shorter.
HAKI_STUN_CHANCE = .30
HAKI_STUN_DURATION = .25
HAKI_CC_EFFECTS = frozenset((30, 35, 36, 39, 62, 66, 88))
# Each enemy hit by the E follow-up punch shortens the Gatling cooldown.
PUNCH_ULT_REFUND_MS = 1000
PUNCH_ULT_REFUND_MAX_MS = 4000
# Gear 3/4 Gatling: continuous slow; each punch has a 25% chance of a light stun (owner).
GATLING_CC_FROM_GEAR = 2
GATLING_SLOW_MS = 800
GATLING_STUN_CHANCE = .25
GATLING_STUN_MS = 200
# Each Gatling punch that lands shortens the E and Haki cooldowns.
GATLING_REFUND_MS = 400
COMBAT_MS = 4000
COMBAT_RANGE = 480
SHOCKWAVE_RADIUS = 216
SHOCKWAVE_MS = 750


@dataclass(frozen=True)
class GearProfile:
    level: int
    seconds: int
    movement: float
    basic_speed: float
    basic_radius: int
    basic_power: D
    dash_range: int
    dash_speed: int
    punch_range: int
    punch_width: int
    push: int
    punch_power: D
    punch_stun_ms: int
    windup_ms: int
    recovery_ms: int
    channel_ms: int
    channel_range: int
    channel_angle: int
    channel_hits: int
    channel_power: D
    channel_start_range: int
    channel_start_angle: int
    channel_movement: float
    fist_scale: float
    fist_playback: float


GEARS = (
    GearProfile(1, 0, 1, 1, 0, D('1'), 336, 1050, 360, 72, 290, D('1.66'), 240, 65, 120,
                2800, 375, 66, 14, D('.325'), 160, 26, 0, .90, 1),
    GearProfile(4, 30, 1.12, 1.25, 4, D('1'), 380, 1540, 375, 80, 265, D('1.73'), 220, 35, 70,
                2240, 405, 74, 16, D('.325'), 176, 30, 0, 1.00, 1.25),
    GearProfile(8, 70, .96, .90, 12, D('1.12'), 336, 875, 400, 118, 340, D('2.07'), 380, 125, 180,
                2520, 440, 84, 14, D('.44'), 196, 34, .40, 1.16, .90),
    GearProfile(12, 120, 1.16, 1.40, 9, D('1.16'), 408, 1730, 420, 104, 320, D('1.93'), 320, 30, 55,
                2000, 540, 96, 20, D('.48'), 238, 40, .47, 1.26, 1.5),
)
# Attack origins follow the hull profiles and are independent of the atlas dimensions.
MUZZLE = (23, 23, 32, 28)
BASE_MUZZLES = {313: 23, 314: 23, 315: 29}

# Tooltip markup (client parser): #COLOR_rrggbb_text_END# colours a run, #ENTER# breaks a line.
def _c(color, text):
    return f'#COLOR_{color}_{text}_END#'


def _n(text):
    return _c('00ff00', text)


def _t(text):
    return _c('fff333', text)


def _lines(*lines):
    return '#ENTER#'.join(lines)


_SKILL, _BASIC, _PHYS = _c('f108e3', 'Kỹ năng'), _c('e88f1c', 'Đánh thường'), _c('ffae0d', 'Vật lý')
_HEAD = '#COLOR_ffd24a_◆ {}_END#'

SKILL_TEXT = {
    BASIC: ('Đòn đánh thường', _lines(
        f'{_BASIC} · {_PHYS} · {_c("1bc38e", "Đạn bay")}', '',
        '• Bắn đạn vật lý theo Gear hiện tại.',
        f'• {_t("Gear 3 và 4")}: đạn nổ khi trúng, gây {_n("60%")} sát thương lên địch xung quanh.',
        '• Haki thay đổi dạng đạn.')),
    PASSIVE: ('Thân Cao Su', _lines(
        _HEAD.format('NỘI TẠI'),
        f'• Khi máu tụt dưới {_n("40%")}: miễn sát thương trong {_n("3 giây")}.',
        f'• Đòn kích hoạt giữ Luffy lại ít nhất {_n("1 HP")}.',
        _c('7fd8ff', 'Hồi chiêu: 30 giây'))),
    DASH: ('Lướt Cao Su', _lines(
        f'{_SKILL} · {_PHYS}', '',
        '• Lướt theo hướng chọn.',
        f'• Trong {_n("3 giây")}, bấm E lần nữa để tung {_t("Cú Đấm Đàn Hồi")}.')),
    PUNCH: ('Cú Đấm Đàn Hồi', _lines(
        f'{_SKILL} · {_PHYS}', '',
        '• Đấm mạnh, đẩy lùi mục tiêu rồi làm choáng khi nó dừng lại.',
        '• Va vào tường/vật: thêm sát thương và choáng lâu hơn.',
        f'• Mỗi địch trúng đấm giảm {_n("1 giây")} hồi chiêu Gatling Cao Su (tối đa {_n("4 giây")}).')),
    SPACE: ('Gatling Cao Su', _lines(
        f'{_SKILL} · {_PHYS}', '',
        f'• {_t("Giữ Space")}: đấm liên tục theo chuột; cú đấm vươn xa và tỏa rộng dần, bám theo từng địch trong vùng.',
        f'• Hút máu {_n("20%")} lượng máu địch mất.',
        f'• Trúng liên tiếp cùng mục tiêu: {_n("+4%")} xuyên giáp mỗi cú (tối đa {_n("24%")}).',
        f'• Mỗi cú trúng giảm {_n("0,4 giây")} hồi chiêu E và Haki.',
        f'• {_t("Gear 3 và 4")}: vừa đấm vừa đi chậm được, làm chậm {_n("35%")}, mỗi cú có {_n("25%")} gây choáng nhẹ.',
        f'• {_t("Gear 4")}: đi nhanh hơn, đấm xa và mạnh hơn.',
        _c('b9b9b9', 'Thả phím, cạn nội năng hoặc bị ngắt chiêu sẽ dừng đấm.'),
        _c('7fd8ff', 'Hồi chiêu: 25 giây'))),
    EVOLUTION: ('Tiến Hóa Gear', _lines(
        '• Đến mốc thời gian, nút R tự chuyển sang Tiến Hóa.',
        '• Bấm R để lên 1 Gear, kể cả khi đang giao tranh.',
        f'• Gear được {_n("giữ tới hết trận")}.',
        _c('7fd8ff', 'Hồi chiêu: không có, chiêu tự mở theo thời gian trận.'))),
    HAKI: ('Haki', _lines(
        f'{_SKILL}', '',
        f'• Bật Haki trong {_n("6 giây")} (khi đang chờ mốc tiến hóa hoặc đã ở Gear 4).',
        f'• Hút máu {_n("5/10/15/20%")} sát thương vật lý (Gear 1/2/3/4).',
        f'• {_t("Kháng khống chế")}: chỉ {_n("30%")} khả năng bị choáng, trói, câm lặng hoặc làm chậm; nếu dính thì ngắn hơn {_n("75%")}.',
        f'• {_t("Gear 4")}: làm choáng địch trong vòng Bá Vương ngay khi bật.',
        _c('7fd8ff', 'Hồi chiêu: 18 giây'))),
}


def kit_payload():
    return {
        'tankId': TANK_ID, 'basic': BASIC, 'dash': DASH, 'punch': PUNCH, 'space': SPACE,
        'gatlingHit': GATLING_HIT, 'gatlingTracksTargets': True, 'punchSound': 'zh_CN/sound/bullet/jurenzhiqiang.mp3',
        'evolution': EVOLUTION, 'haki': HAKI, 'markers': FORM_MARKERS, 'hakiMarkers': HAKI_MARKERS,
        'stun': HAKI_STUN, 'shockwaveRadius': SHOCKWAVE_RADIUS, 'channelMarker': CHANNEL_MARKER, 'basicVariants': BASIC_TEMPLATES, 'hakiBasics': HAKI_BASICS,
        'recastMs': RECAST_MS, 'rushCooldown': RUSH_COOLDOWN, 'hakiMs': HAKI_MS, 'hakiCooldown': HAKI_COOLDOWN,
        'muzzle': MUZZLE, 'baseMuzzles': BASE_MUZZLES,
        'stages': [{
            'seconds': g.seconds, 'level': g.level, 'dashRange': g.dash_range, 'dashSpeed': g.dash_speed,
            'punchRange': g.punch_range, 'punchWidth': g.punch_width,
            'channelMs': g.channel_ms, 'channelRange': g.channel_range, 'channelAngle': g.channel_angle,
            'channelHits': g.channel_hits, 'channelStartRange': g.channel_start_range,
            'channelStartAngle': g.channel_start_angle, 'channelMovement': g.channel_movement,
            'fistScale': g.fist_scale, 'fistPlayback': g.fist_playback,
            'basicRadius': g.basic_radius, 'hakiBasicRadius': g.basic_radius + 7,
        } for g in GEARS],
        'skills': {ident: {'name': name, 'description': desc} for ident, (name, desc) in SKILL_TEXT.items()},
    }


def studio_skill_row(skill_id, row, gear=0):
    text_id = BASIC if skill_id in (*BASIC_TEMPLATES, *HAKI_BASICS) else skill_id
    if text_id not in SKILL_TEXT:
        return row
    name, description = SKILL_TEXT[text_id]
    row = {**row, 'szName': name, 'szDesc2': description}
    profile = GEARS[gear]
    if skill_id == DASH:
        row.update(iRange=profile.dash_range, iSelectRange=profile.dash_range)
    elif skill_id == PUNCH:
        row.update(iRange=profile.punch_range, iSelectRange=profile.punch_range, iSRangeParam=profile.punch_width)
    elif skill_id == SPACE:
        row.update(iRange=profile.channel_range, iSelectRange=profile.channel_range, iSRangeParam=profile.channel_angle)
    return row
