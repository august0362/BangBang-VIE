// Kakashi: held shocks (Lôi Độn), their two buff counters and the evolved ultimate.
// Server rules live in server/bangbang/gameplay/tanks/kakashi.py.
const BLINK_BUFF = 330111, SHOCK_BUFF = 330112, STUN_BUFF = 330145;
const BLINK_SKILL = 330141, SHOCK_SKILL = 330161;
// One id per tier (5/10/15/20 shocks), so the aiming circle shows the real radius.
const STORM_RADIUS = {330321: 240, 330322: 288, 330323: 346, 330324: 415};
const STORM_SKILLS = Object.keys(STORM_RADIUS).map(Number), STORM_SKILL = 330321;

const files = {
  blink_shock: [1536, 1536, 1009769, "21888f0cc3cebbb2d77bc61be88c0761d3cc2189b2c4c5771e131b2b7d65f747"],
  blink_shock_10644: [1536, 1536, 986093, "4faa9f6552ef81160690b25a53b281524f74584af311360e7be437a84d4a205c"],
  blink_shock_10644_pink: [1536, 1536, 1206293, "975cc7cd4e282976d4f1f5e9c8ff6c4a470c10dc21089950bf94e858188dacfc"],
  blink_shock_384: [1536, 1536, 1081055, "b95df7c87d6fe2019fe0778bdde7df88494e3e12ec6a26e76e747da5f3e137c3"],
  blink_shock_385: [1536, 1536, 1203134, "b3ffb3084f8386d8e9e06a9b0080dc8f8406a5f435ca843205d84dd61a554857"],
  icon_blink_shock: [128, 128, 33572, "79259ab606f924e3ca871124be390bc50727e25ce511caf3f58b42941937ddeb"],
  icon_blink_shock_10644_pink: [128, 128, 36985, "d1e872968556f3619823c4984b2edd13123f9a8ef9cd3ddc3e77c75bd9ceffe6"],
  icon_shock: [128, 128, 34000, "19136d430830f11578babb1b8805f9757b0dc0437fa972c952f01988555bc6f5"],
  icon_shock_10644_pink: [128, 128, 37143, "5119c00d03e8ace5e74f8f6c19eacd67650ee2c7c786b0731f36678cda6845a2"],
  icon_storm: [128, 128, 35849, "38fb3cc388606a5d6b84f374bc7e9e66f3c2f27f727f4d328bee035ef10052c8"],
  icon_storm_10644_pink: [128, 128, 37735, "c03b43ca5c196da73a4ec3d92854a99e51d2f592ced330d92518ccffb1f09676"],
  icon_stun: [128, 128, 30334, "56573163854112254e19a7b5c1c8fff4688a4727fed7398f1b018d30a0eae033"],
  icon_stun_10644_pink: [128, 128, 33900, "f48148431862f6109cbdd6d2a1e4054219b62d10238a24bf93fa9f4827b0dfed"],
  shock: [1280, 960, 991407, "8827e43f912af7f38142a3b8af259a93fa33be862a3d06ed4ec343fa3aec6877"],
  shock_10644: [1280, 960, 892809, "efccb39594c2a18bcd7617c8eba53728043216b15ce0ac1623c939565bd2e3de"],
  shock_10644_pink: [1280, 960, 1109228, "b7c4fc5041c413753c1ef7db7892351966598b6293f3abbf82c5b37257c159d0"],
  shock_384: [1280, 960, 1027410, "b71e79126f360f18e2c0a211ed0d6da1c9faccf75dac67fae2a79fdafb030dfe"],
  shock_385: [1280, 960, 1132292, "49bfc7869fe5c0463a5df599bed76759c4f7beaf29f5f8b15ea15e7a09b2c348"],
  storm: [2048, 2048, 1679194, "ee707baf87a16d9088959f338b31f8ee85d6f126f2d38c6ecc16931ba551d4e8"],
  storm_10: [2048, 2048, 2211553, "61d6bbccb24c342b263c8aa1e9aa2133199ae8d7594f91e487a8ca6ac6a2f039"],
  storm_10644: [2048, 2048, 1720197, "e346a6083e0e8f89c93b5e5ff01f28fc7e411513c3c7e2b19d4bf4fef22efa28"],
  storm_10644_pink: [2048, 2048, 2127202, "aec1c64dcea8aaa374ec94eadc5037d46ccafa66f35fe85622c153caa7c29623"],
  storm_10_10644: [2048, 2048, 2062341, "2e0a291063fad589241cbc7a7c0d2b2134c9fb0e544ac08e9744aa3d01330d3a"],
  storm_10_10644_pink: [2048, 2048, 2556339, "5d2279cf5d69554a1d71d6459627d81f6d5373c1af4cbe36f2e538e19a01d10f"],
  storm_10_384: [2048, 2048, 2329962, "2bf7ff39d9c0de80537a404801fad95167bbbbbb6875b1408e328521d9cf60aa"],
  storm_10_385: [2048, 2048, 2604565, "2660312c3fd9ac8e38e6efd8460737023e1d5d199a7401a2321c22ec57d28ee1"],
  storm_15: [2048, 2048, 2711553, "13e1f619b0ba4c528d823a5133b877826914d1db0f7abfb2b0e521aebd6b973b"],
  storm_15_10644: [2048, 2048, 2444761, "c36c8083f9a3dbf9f6e1ed172fd42da93c1185f2ad02d23cdcdfe2a076a51687"],
  storm_15_10644_pink: [2048, 2048, 3019264, "439f7911369816dbad86ffa483bbe24827454fa96b7198b5f5f694aef68fda2f"],
  storm_15_384: [2048, 2048, 2777608, "2fee56be6195ae124cd064527f9bd3f51950ac458f3ee2ad9c5a672c9f0ece4e"],
  storm_15_385: [2048, 2048, 3081633, "809b119b2065fb52b7be4de00c655a002078840ae252be182f20514762b4f90e"],
  storm_20: [2048, 2048, 3170621, "69bdfd7adb4e05f55781a75b9515a6c561e5fbb959cc36445f9686abb08ebf2c"],
  storm_20_10644: [2048, 2048, 2758389, "7d331bb2c9949328d2ea8904a227d785dd194316ae3ed2f43d5093e1e5d99473"],
  storm_20_10644_pink: [2048, 2048, 3437480, "a53500b8e9f6d67ed68f93477d4c7bb635c4de81e2e9f3e69b60924ee15fba3b"],
  storm_20_384: [2048, 2048, 3190222, "14b17fe09f98f87511631311f8e6f29b791a7d43225fc6c64280e61b96457c3c"],
  storm_20_385: [2048, 2048, 3533289, "9a650adbed986f74a0d4a322789a9f380e4b9d96c1d327357b3a331498f0140c"],
  storm_384: [2048, 2048, 1911301, "f84ec7e17b803fd42d4dece71bc7c98ef566c52ca348211fe0005b08ff4f180a"],
  storm_385: [2048, 2048, 2143894, "d5b082fbf567e4708b55fc2d2fcadd2789029e1e0bc1f069ad55aabdcf19b5be"],
  stun: [768, 128, 83239, "e35b983fd3278e3938ae98162b090b28fcd5b41d0ed4e1cf1f5ba0edd45bac91"],
  stun_10644: [768, 128, 101727, "b547b58e42445982bd7d601a0439c4e9994fdf09bb2d79e457ac707f0e535f62"],
  stun_10644_pink: [768, 128, 121160, "209810714c0829a1a35db58dc89abb87e801b90c41d31de51af23b98d803f55e"],
  stun_384: [768, 128, 92052, "25c9888e1b63de86b903f94f32ab4bd5cee78c29ce58577246ca19533d411bb3"],
  stun_385: [768, 128, 115798, "a10d95bb3646f6d9701ec8587852484dd391ff6c93cc89cb95c827e97e991fd0"],
};
// Skin 10644 uses the pink set; "_10644" is its blue-white alternative.
const LOOKS = {383: "", 384: "_384", 385: "_385", 10644: "_10644_pink"};
const PINK = 10644;
function sprite(name) {
  const [width, height, bytes, sha256] = files[name];
  const logical = "kakashi/" + name + ".png";
  const url = new URL("../bb_icons/" + logical + "?v=" + sha256.slice(0, 12), import.meta.url).href;
  return {logical, url, width, height, bytes, sha256, exists: true, category: "original", status: "ready", mode: "RGBA"};
}
const iconSet = suffix => Object.freeze({shock: sprite("icon_shock" + suffix), blink: sprite("icon_blink_shock" + suffix),
  storm: sprite("icon_storm" + suffix), stun: sprite("icon_stun" + suffix)});
export const kakashiIcons = iconSet("");
export const kakashiPinkIcons = iconSet("_10644_pink");

// [file, columns, frames, cell, impact point, scale]: 24 fps sheets read left to right.
// The shock circle is 120 px in its cell, the storm's is 200 px and grows with the tier.
const SHOCK = ["shock", 4, 12, [320, 320], [160, 160], 1];
const BLINK = ["blink_shock", 4, 12, [384, 512], [192, 352], 1];
const STUN = ["stun", 6, 6, [128, 128], [64, 64], 1];
const storm = (file, radius) => [file, 4, 16, [512, 512], [256, 256], radius / 200];
// Scene items: the server drops a marker and its removal plays the sheet.
const STRIKES = {330161: SHOCK, 330162: BLINK, 330321: storm("storm", 240), 330322: storm("storm_10", 288),
  330323: storm("storm_15", 346), 330324: storm("storm_20", 415)};
function sheet([file, columns, count, [w, h], [x, y], scale], look) {
  const asset = sprite(file + LOOKS[look]);
  const frames = Array.from({length: count}, (_, i) => ({sourceFrame: i + 1, w, h,
    sx: i % columns * w, sy: Math.floor(i / columns) * h,
    drawWidth: w * scale, drawHeight: h * scale, offsetX: -x * scale, offsetY: -y * scale}));
  return {...asset, derived: {asset, frames, timing: {nominalTickMs: 1000 / 24, ticksPerFrame: 1}}};
}
// The removed marker's picture for its owner's skin; other items keep their own.
export function kakashiStrike(item, owner) {
  return item?.bbSkinFx?.[owner?.externalId] ?? item?.resources?.szRemoveSwf;
}
// Skins 384 and 385 share the stun buff id with the original look.
export function kakashiStun(actor, sequence, catalog) {
  if (sequence?.source?.logical !== "kakashi/stun.png" || !LOOKS[actor?.externalId]) return sequence;
  const page = catalog.assets["kakashi/stun" + LOOKS[actor.externalId] + ".png"];
  return page ? {...sequence, sagePage: page} : sequence;
}
function installArt(catalog) {
  const manifests = catalog.dependencyManifests?.tanks?.[10000055];
  const marker = catalog.sceneItems?.[330151];
  if (!manifests || !marker) return;
  for (const [id, spec] of Object.entries(STRIKES)) {
    const bbSkinFx = Object.fromEntries(Object.keys(LOOKS).map(look => [look, sheet(spec, look)]));
    catalog.sceneItems[id] = {...marker, nItemId: Number(id), nShakeType: id >= STORM_SKILL ? 2 : null, bbSkinFx,
      resources: {...marker.resources, szRemoveSwf: bbSkinFx[383]}};
  }
  for (const look of Object.keys(LOOKS)) {
    const manifest = manifests.baseByExternal?.[look] ?? manifests.skins?.[look];
    if (!manifest) continue;
    const icons = look == PINK ? kakashiPinkIcons : kakashiIcons;
    for (const asset of [...[...Object.values(STRIKES), STUN].map(([file]) => sprite(file + LOOKS[look])), ...Object.values(icons)]) {
      if (manifest.logicalResources.includes(asset.logical)) continue;
      catalog.assets[asset.logical] = asset;
      manifest.logicalResources.push(asset.logical);
      manifest.originalSources.push(asset);
      manifest.assetUrls.push(asset.url);
      manifest.imageUrls.push(asset.url);
      manifest.decodedImageBytes += asset.width * asset.height * 4;
    }
  }
}

// What each new or changed id loads when it first shows up in a match. The big sheets come with
// the tank's own look (installArt), so one Kakashi never downloads the other looks.
function registerRuntime(catalog) {
  const runtime = (catalog.dependencyManifests ??= {}).runtime ??= {};
  const add = (kind, id, ...assets) => {
    for (const asset of assets) catalog.assets[asset.logical] ??= asset;
    (runtime[kind] ??= {})[id] = {logicalResources: assets.map(asset => asset.logical), missing: []};
  };
  add("skill", SHOCK_SKILL, kakashiIcons.shock, kakashiPinkIcons.shock);
  for (const id of STORM_SKILLS) add("skill", id, kakashiIcons.storm, kakashiPinkIcons.storm);
  add("buff", SHOCK_BUFF, kakashiIcons.shock, kakashiPinkIcons.shock);
  add("buff", BLINK_BUFF, kakashiIcons.blink);
  add("buff", 470111, kakashiPinkIcons.blink);
  add("buff", STUN_BUFF, kakashiIcons.stun);
  add("buff", 470145, kakashiPinkIcons.stun, sprite("stun" + LOOKS[PINK]));
  const marker = catalog.sceneItems?.[330151]?.resources ?? {};
  const own = Object.entries(marker).filter(([key, asset]) => key !== "szRemoveSwf" && asset?.logical).map(([, asset]) => asset);
  for (const id of Object.keys(STRIKES)) if (catalog.sceneItems?.[id]) add("scene", id, ...own);
}

const lines = (...rows) => rows.join("#ENTER#");
const plain = text => text.replaceAll("#ENTER#", " ").replace(/#(?:COLOR_\w{6}|EN|PH)_/g, "")
  .replace(/_(?:END|ER|IC)#/g, "").replace(/\s+/g, " ").trim();
const SKILL = "#COLOR_f108e3_Kỹ năng_END#", ENERGY = "#COLOR_df84f3_Năng lượng_END#";

const chargeRules = [
  "#COLOR_ffd24a_◆ LÔI THUẤN_END#",
  "• Mỗi lần dùng kỹ năng (E, Space, R) nhận #COLOR_00ff00_1_END# lượt, tồn tại #COLOR_00ff00_3 giây_END#.",
  "• Bấm chuột: dịch chuyển tối đa #COLOR_00ff00_300_END# về phía ngắm rồi phóng sét quanh điểm đáp, gây #EN_100%_ER# sát thương #COLOR_df84f3_Năng lượng_END#, #COLOR_00ff00_70%_END# choáng #COLOR_00ff00_0,5 giây_END#.",
  "• Hết 3 giây chưa dùng thì chuyển thành #COLOR_00ff00_1_END# lượt Lôi Kích.",
  "",
  "#COLOR_ffd24a_◆ LÔI KÍCH_END#",
  "• Bấm chuột: sét đánh ngay xuống chỗ con trỏ, tầm #COLOR_00ff00_480_END#, bán kính #COLOR_00ff00_120_END#, gây #EN_60%_ER# sát thương #COLOR_df84f3_Năng lượng_END#, #COLOR_00ff00_25%_END# choáng #COLOR_00ff00_0,5 giây_END#.",
  "• Tích tối đa #COLOR_00ff00_20_END# lượt, giữ tới khi dùng. #COLOR_fb0404_Chết thì mất hết_END#.",
  "",
  "#COLOR_ff8a3d_◆ CÁCH DÙNG_END#",
  "• Chỉ #COLOR_fff333_bấm chuột_END# mới dùng lượt, mỗi lần bấm #COLOR_00ff00_1_END# lượt. Tự động bắn và giữ chuột vẫn là đạn thường.",
  "• Không chờ nhịp bắn và không làm súng phải chờ. Có cả hai loại thì Lôi Thuấn dùng trước.",
];
const stormRules = [
  "#COLOR_ff2340_◆ ĐẠI LÔI ĐỘN_END#",
  "• Từ #COLOR_00ff00_5_END# lượt Lôi Kích, Space đổi thành đợt sét lớn đánh xuống vùng bạn chọn, tầm #COLOR_00ff00_600_END#, #COLOR_00ff00_25%_END# choáng #COLOR_00ff00_0,5 giây_END#.",
  "• Càng nhiều lượt càng mạnh, mỗi mốc tăng #COLOR_00ff00_x1,2_END# phạm vi và sát thương:",
  "   – #COLOR_00ff00_5_END# lượt: bán kính #COLOR_00ff00_240_END#, #EN_300%_ER# sát thương #COLOR_df84f3_Năng lượng_END#.",
  "   – #COLOR_00ff00_10_END# lượt: bán kính #COLOR_00ff00_288_END#, #EN_360%_ER#.",
  "   – #COLOR_00ff00_15_END# lượt: bán kính #COLOR_00ff00_346_END#, #EN_432%_ER#.",
  "   – #COLOR_00ff00_20_END# lượt: bán kính #COLOR_00ff00_415_END#, #EN_518%_ER#.",
  "• Tiêu hết #COLOR_00ff00_5/10/15/20_END# lượt của mốc đã đạt, phần lẻ được giữ lại.",
  "• Không tốn Chakra, không chờ hồi chiêu, không cho thêm lượt sét.",
];
const texts = [
  {ids: [330101, 470101], cooldownMs: 0, description: lines(
    "#COLOR_ffd24a_◆ NỘI TẠI_END#",
    "• Chakra tối đa #COLOR_00ff00_150_END#, mỗi giây hồi #COLOR_00ff00_5_END#.",
    "• Kỹ năng trúng Tank địch: hồi #COLOR_00ff00_10_END# Chakra và tăng #COLOR_00ff00_10%_END# sát thương trong #COLOR_00ff00_5 giây_END#, tối đa #COLOR_00ff00_5_END# tầng.",
    "• Nhận sát thương chí tử: tự dùng Thế Thân, để lại khúc gỗ, ẩn thân #COLOR_00ff00_2,5 giây_END#, bất tử #COLOR_00ff00_0,5 giây_END# đầu, tăng #COLOR_00ff00_50%_END# tốc chạy.",
    "", ...chargeRules, "", ...stormRules, "",
    "#COLOR_7fd8ff_Hồi Thế Thân chí tử: 30 giây_END#")},
  {ids: [330201, 470201], cooldownMs: 10000, description: lines(
    SKILL, "",
    "#COLOR_ffd24a_◆ SAO CHÉP_END#",
    "• Trỏ vào hoặc gần một Tank trong tầm #COLOR_00ff00_960_END# để chép kỹ năng E của Tank gần con trỏ nhất.",
    "• Chưa dùng thì giữ mãi. Dùng xong mới chép được chiêu khác.",
    "",
    "#COLOR_ff8a3d_◆ KHI ĐANG GIỮ CHIÊU CHÉP_END#",
    "• #COLOR_fff333_Bấm E_END#: dùng chiêu đã chép, tung ra khi nhả phím.",
    "• #COLOR_fff333_Giữ E 0,5 giây_END#: bỏ chiêu đã chép để chép chiêu khác. Không hoàn Chakra, hồi chiêu vẫn tính từ lúc chép.", "",
    "#COLOR_7fd8ff_Hồi chiêu: 10 giây · 10 Chakra_END#")},
  {ids: [330301, 470301], cooldownMs: 30000, description: lines(
    SKILL + " · #COLOR_df84f3_Năng lượng_END#", "",
    "#COLOR_ffd24a_◆ KHÔNG GIAN THẦN UY_END#",
    "• Tạo không gian quanh mình trong #COLOR_00ff00_3 giây_END#: mọi mục tiêu bên trong, kể cả đồng đội, không thể di chuyển, tấn công và gần như miễn mọi sát thương.",
    "• Kakashi ở bên trong hồi #EN_75%_ER# Máu mỗi giây.",
    "• Khi tự kết thúc, gây #EN_339%_ER# sát thương #COLOR_df84f3_Năng lượng_END# lên địch trong vùng.",
    "• Bấm lại sau #COLOR_00ff00_1 giây_END# để đóng sớm, khi đó không gây sát thương.",
    "", ...stormRules,
    "• #COLOR_fff333_Phải xả Đại Lôi Độn xong_END# mới mở lại được Không Gian Thần Uy.", "",
    "#COLOR_7fd8ff_Hồi chiêu: 30 giây · 75 Chakra_END#")},
  {ids: [330401, 470401, 330411, 470411], description: lines(
    SKILL + " · #COLOR_df84f3_Năng lượng_END#", "",
    "#COLOR_ffd24a_◆ LÔI THIẾT ĐAO_END#",
    "• Lao #COLOR_00ff00_480_END# về phía ngắm. Trúng địch đầu tiên thì gây #EN_175%_ER# sát thương #COLOR_df84f3_Năng lượng_END# lên nó và địch xung quanh, đẩy lùi và giảm #COLOR_00ff00_50%_END# tốc chạy trong #COLOR_00ff00_2 giây_END#.",
    "• Trong #COLOR_00ff00_2 giây_END# sau khi dùng, nếu trúng sát thương kỹ năng thì tự dùng Thế Thân.",
    "", ...chargeRules, "",
    "#COLOR_7fd8ff_Hồi chiêu: 8 giây · 25 Chakra_END#")},
  {ids: [BLINK_SKILL, 470141], cooldownMs: 0, name: "Lôi Thuấn",
    description: lines("#COLOR_e88f1c_Đánh thường_END# · " + ENERGY, "", ...chargeRules)},
  {ids: [SHOCK_SKILL], cooldownMs: 0, name: "Lôi Kích",
    description: lines("#COLOR_e88f1c_Đánh thường_END# · " + ENERGY, "", ...chargeRules)},
  {ids: STORM_SKILLS, cooldownMs: 0, name: "Đại Lôi Độn",
    description: lines(SKILL + " · " + ENERGY, "", ...stormRules,
      "• Xả xong, Space trở lại [Không Gian Thần Uy]; hồi chiêu của chiêu đó không đổi.", "",
      "#COLOR_7fd8ff_Hồi chiêu: không_END#")},
];

function patch(map, suffix, fields) {
  if (!map) return;
  for (const text of texts) for (const id of text.ids) {
    const row = map[id + suffix];
    if (row && typeof row === "object") map[id + suffix] = {...row, ...fields(text)};
  }
}
const withName = (text, key, fields) => text.name ? {...fields, [key]: text.name} : fields;
const withCooldown = (text, key, fields) => text.cooldownMs == null ? fields : {...fields, [key]: text.cooldownMs};
function patchSkillText(map) {
  if (!map) return;
  for (const id of [SHOCK_SKILL, ...STORM_SKILLS]) map[id] ??= {skillId: id, level: 1, mpCost: 0};
  patch(map, "", text => withName(text, "name", withCooldown(text, "cooldownMs", {description: text.description})));
}

export function installKakashiBattle(catalog) {
  const {skills, buffs} = catalog ?? {};
  if (!skills?.[BLINK_SKILL] || !skills[330301] || !buffs?.[BLINK_BUFF]) return catalog;
  const instant = {iCoolTime: 0, iMpCost: null, iReadyEffect: null, iReadyTime: null, nSingBreakType: null};
  // The point class (iSType 1) keeps the cursor aim for auto-fire while shocks are held.
  skills[SHOCK_SKILL] = {...skills[BLINK_SKILL], ...instant, nId: SHOCK_SKILL, fEffect: null, iRange: 480, iSelectRange: 120};
  for (const id of STORM_SKILLS) skills[id] = {...skills[330301], ...instant, nId: id, fEffect: null,
    iSType: 1, iSRangeType: 0, bbCircle: true, iRange: 600, iSelectRange: STORM_RADIUS[id],
    szIconPath1: "icon_storm.png", resources: {...skills[330301].resources, szIconPath1: kakashiIcons.storm}};
  // R's row covers the dash and its hit (330411); only R itself has a cooldown.
  patch(skills, "", text => withName(text, "szName", withCooldown(text, "iCoolTime",
    {szDesc: text.description, szDesc2: plain(text.description)})));
  patchSkillText(catalog.modePresentation?.skillText);

  const counter = {iStackCount: 20, isShow: 1, hudVisible: true, hudStackCountVisible: true};
  const icon = asset => ({szBuffIcon: asset.logical.split("/").at(-1), resources: {szBuffIcon: asset}});
  for (const id of [BLINK_BUFF, 470111]) if (buffs[id]) buffs[id] = {...buffs[id], ...counter,
    ...icon(id === BLINK_BUFF ? kakashiIcons.blink : kakashiPinkIcons.blink),
    iPersistTime: 3000, hudHideExistTime: false, szBuffName: "Lôi Thuấn",
    szBuffDesc: "Bấm chuột để dịch chuyển rồi phóng sét, 70% choáng 0,5 giây. Hết 3 giây chưa dùng thì thành 1 lượt Lôi Kích."};
  buffs[SHOCK_BUFF] = {nBuffId: SHOCK_BUFF, iAspect: 1, iBuffLayer: null, iUseNum: -1, nEffectType: 0,
    nBuffShowType: null, szBuffSwf: null, ...counter, ...icon(kakashiIcons.shock), bbSkinIcons: {[PINK]: kakashiPinkIcons.shock},
    iPersistTime: -1, hudHideExistTime: true, canonicalNativeBuffIds: [SHOCK_BUFF], szBuffName: "Lôi Kích",
    szBuffDesc: "Bấm chuột để sét đánh xuống chỗ con trỏ, tầm 480, 25% choáng 0,5 giây. Tích tối đa 20, chết thì mất hết. Từ 5 lượt, Space thành Đại Lôi Độn; mốc 10/15/20 mạnh hơn."};
  for (const id of [STUN_BUFF, 470145]) if (buffs[id]) buffs[id] = {...buffs[id], iPersistTime: 500, resources: {
    szBuffIcon: (id === STUN_BUFF ? kakashiIcons : kakashiPinkIcons).stun, szBuffSwf: sheet(STUN, id === STUN_BUFF ? 383 : PINK)},
    szBuffName: "Lôi Độn", szBuffDesc: "Bị choáng 0,5 giây."};
  installArt(catalog);
  registerRuntime(catalog);
  return catalog;
}

export function installKakashiUI(ui) {
  if (ui?.hud?.skills) {
    const row = (id, asset) => ui.hud.skills[id] =
      {nId: id, szIconPath1: asset.logical.split("/").at(-1), logical: asset.logical, asset};
    for (const id of STORM_SKILLS) row(id, kakashiIcons.storm);
    row(SHOCK_SKILL, kakashiIcons.shock);
    row(BLINK_SKILL, kakashiIcons.blink);
    row(470141, kakashiPinkIcons.blink);
    ui.hud.kakashiPink = Object.fromEntries([[SHOCK_SKILL, kakashiPinkIcons.shock],
      ...STORM_SKILLS.map(id => [id, kakashiPinkIcons.storm])]);
  }
  for (const icon of [...Object.values(kakashiIcons), ...Object.values(kakashiPinkIcons)]) ui?.resources?.set?.(icon.logical, icon);
  patch(ui?.garage?.skills, ":1", text => withName(text, "name", withCooldown(text, "cooldownMs", {
    description: text.description, description2: plain(text.description),
    nativeDescription: plain(text.description), nativeDescription2: plain(text.description)})));
  patchSkillText(ui?.modes?.skillText);
  return ui;
}
