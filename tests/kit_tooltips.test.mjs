import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const site = new URL("https://example.test/html5/");
globalThis.location = site;
globalThis.window = globalThis;
globalThis.document = {
  baseURI: site.href, createElement: () => ({relList: {supports: () => true}, style: {}}),
  getElementById: () => null, addEventListener() {},
};
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({matches: false});
globalThis.fetch = async input => {
  const path = new URL(input, site).pathname;
  if (path.includes("/api/")) return new Response(null, {status: 404});
  return new Response(read("assets/html5/" + path.split("/").pop()));
};

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const file = Object.values(imports).find(path => path.startsWith("./bundles/ui_asset_registry-"));
const {M: Battle, be: Lobby, tankSkillTooltipContent: tooltipContent} = await import(new URL("client/dist/" + file, root));
const lobby = new Lobby();
await lobby.load();
const scene = await new Battle().loadCatalog();

// Every id of a skill (base and skins), its cooldown and the numbers it must show.
const SKILLS = [
  [[318201], 7500, /8% máu tối đa/],
  [[318301], 36000, /280%.*40%/s],
  [[318401], 12000, /156,8%/],
  [[322201], 10000, /Bấm lại.*không lộ diện/],
  [[322401], 0, /Tích tối đa 2 lượt.*hồi đầy cả 2 lượt/],
  [[377201, 677201], 6000, /247,5%/],
  [[377401, 677401], 8000, /192,5%/],
  [[377301, 677301], 15000, /80%.*không tự cấp tàng hình.*vật phẩm hoặc hiệu ứng khác.*thời gian còn lại/],
  [[360201, 493201, 494201], 8000, /55% công năng lượng/],
  [[385101], 0, /hồi 10 mỗi 3 giây.*150%.*3% máu tối đa \+ 5% máu đã mất/s],
  [[385201], 8000, /135%.*0,6 giây.*187%/s],
  [[385401, 385411, 385421], 8000, /101% \/ 126% \/ 158%/],
  [[301101, 301111, 404101, 404111], 0, /1% máu tối đa \+ 3% máu đã mất/],
  [[301401, 404401], 6000, /1% máu tối đa \+ 3% máu đã mất.*171%/s],
  [[375101, 675101], 0, /30% tốc độ.*20% sát thương vật lý và năng lượng.*15% sát thương chuẩn.*20%.*20%.*1,5% máu tối đa.*1 tầng, tối đa 20 tầng.*từ 10 tầng: E đổi thành Bộc Phát/s],
  [[375201, 675201], 8000, /125%.*165%.*BỘC PHÁT.*320.*10 đến 20 tầng.*10% đến 20% máu tối đa.*150 đến 220.*80 đến 180.*5 giây/s],
  [[375301, 675301], 25000, /^(?!.*Hồi máu bằng).*288.*245%.*Space.*408.*70%.*30%.*200.*350%.*15%.*180/s],
  [[375401, 675401], 6000, /20% sát thương.*15% sát thương chuẩn.*1,5%.*20 tầng.*Bộc Phát.*145%.*194%/s],
  [[332101, 469101], 0, /25% sát thương/],
  [[332201, 469201], 8000, /68%.*95%.*0,5 giây.*85%/s],
  [[332301, 469301], 30000, /1,5 giây.*50% mọi sát thương.*358%/s],
  [[332401, 469401], 6000, /25% sát thương.*100%.*10%/s],
  // Texts that disagreed with the battle server until 2027-01-01 (skill_texts.js).
  [[416401, 606401], 8000, /dưới 80% máu.*3 giây.*mỗi 10 giây.*42%/s],
  [[416301, 606301], 30000, /195%.*247%.*25% máu hiện tại/s],
  [[311401], 8000, /50% máu tối đa của Hồ Lô.*2% máu mỗi giây.*tối đa 45%/s],
  [[312401, 623401, 923401], 6000, /150% máu tối đa.*10 giây.*4 giây.*221%/s],
  [[321401, 621401], 6000, /choáng 0,75 giây.*2 giây.*25% sát thương.*155%/s],
  [[327401, 427401], 10000, /50% máu tối đa.*12,5% máu mỗi giây.*65%/s],
  [[333401], 10000, /Nguyền Rủa trong 2 giây.*hồi 10 mỗi 3 giây.*187%/s],
  [[341401, 442401], 10000, /hồi 5 năng lượng.*3% máu tối đa và 5 năng lượng.*10 năng lượng/s],
  [[343401, 449401, 473401], 8000, /10% công năng lượng ở 1 tầng, 24% ở 5 tầng, 75% ở 10 tầng.*58%/s],
  [[352201, 474201, 475201], 4000, /Tốn 50 năng lượng.*giảm 50% sát thương kỹ năng/s],
  [[353101, 477101, 478101], 6000, /bản thân 2 giây.*15% máu tối đa.*mỗi 15 giây.*225%/s],
  [[355301, 483301, 484301], 25000, /100%.*15%.*300%.*thêm 25%/s],
  [[355401, 483401, 484401], 10000, /Khi có địch trong tầm 360, tăng 25% tốc chạy/],
  [[357201, 487201, 488201], 8000, /163%.*0,75 giây gây 50%/s],
  [[362401, 497401, 602401], 8000, /7 lần trong 2 giây, địch bị chậm 50% trong 2 giây.*20%.*15%.*40%/s],
  [[364401, 601401, 605401], 8000, /tối đa 4 tầng.*139%.*168%/s],
  [[374401, 674401], 6000, /trong 2 giây, giảm dần.*134%.*67%.*162%/s],
  [[371401, 612401], 8000, /4 kiếm khí.*50% tỉ lệ làm choáng 0,75 giây.*30 giây.*127%/s],
  [[383401], 10000, /5% sát thương và 5% tốc chạy.*1,5 giây.*2 giây/s],
  [[388401], 6000, /trong 2 giây.*hồi 15 năng lượng.*50% đến 90%/s],
  // Quan Vũ: only an execution heals him.
  [[331221, 412221, 415221], 6000, /^(?!.*5% máu tối đa).*25% máu đã mất.*1,5 giây.*150%/s],
  [[351101, 467101, 468101], 0, /^(?!.*hồi phục)(?!.*hồi 25% công).*làm mới dấu/s],
  [[342101, 447101, 448101], 0, /không thể chết trong 2 giây.*45 giây/s],
  [[342201, 447201, 448201], 3500, /216,3% công.*20% giáp vật lý/s],
  [[342301, 447301, 448301], 20000, /255% công.*510% công.*255% công/s],
  [[342401, 447401, 448401], 8000, /không thể chết trong 2 giây.*45 giây.*52,5% công.*1,5 giây/s],
];

test("Reworked skills show the same Vietnamese text in the garage and in battle, for every skin", () => {
  for (const [ids, cooldown, numbers] of SKILLS) {
    for (const id of ids) {
      const skill = lobby.garage.skills[id + ":1"];
      assert.equal(skill.description, scene.skills[id].szDesc, id);
      assert.equal(skill.cooldownMs, cooldown, id);
      const text = tooltipContent(skill).runs.map(run => run.text).join("");
      assert.match(text, numbers, id);
      assert.doesNotMatch(text, /#COLOR|#ENTER|_END#|[\u4e00-\u9fff]/, id);
    }
  }
});

test("The message shown when Quan Vu kills you gives the real execute threshold", () => {
  const tip = scene.localizedText[scene.tanks["10000056"].base.szKillerTips];
  assert.match(tip, /^Khi HP bản thân <25%, \[Space-Thanh Long Trảm\]/);
});

test("Luffy's Haki ring is a circle, like the server's hit area", () => {
  const registry = read("client/dist/" + file).toString();
  assert.match(registry, /_a=e=>\(\{radiusX:e,radiusY:e\}\)/);
  assert.match(registry, /\.\.\._a\(t\.shockwaveRadius\*T\)/);
});

test("The garage shows Dracula's HP from the battle server", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(level => lobby.garage.levels["10000057:" + level].stats.iHp),
                   [3000, 3120, 3301, 3541, 3840, 4200]);
});
