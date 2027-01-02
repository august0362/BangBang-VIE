// One item per skin, its rank and its name: the same table as server/bangbang/gameplay/data/skin_rules.json.
export const SKIN_RULES = {
  "same_skin": {
    "2902001": 2900301,
    "2900802": 2910002,
    "2903002": 2901902,
    "2905003": 2902903,
    "2905002": 2902902,
    "2904003": 2903003,
    "2914001": 2903101,
    "2903501": 2906001,
    "2903502": 2906002,
    "2911001": 2903601,
    "2911002": 2903602,
    "2908001": 2903801,
    "2909001": 2903901,
    "2915001": 2904401,
    "2917001": 2904701
  },
  "ranks": {
    "2903001": "S",
    "2901902": "S",
    "2904001": "S",
    "2904002": "S"
  },
  "names": {
    "2901906": "Hỏa Tinh (Gundam)",
    "2906002": "Đấu Sĩ Vàng",
    "2909002": "Tà Thần Loki",
    "2904011": "Người Sói 2"
  }
};

const QUALITY = {A: 2, S: 3, SS: 4, SSS: 5};

// Drops the second item of each skin and gives the changed ranks and names, before any screen reads the catalog.
export function applySkinRules(assets) {
  const garage = assets?.garage;
  if (!garage?.skins || garage.skinRules) return assets;
  const extra = row => Object.hasOwn(SKIN_RULES.same_skin, row.itemId);
  const quality = id => QUALITY[SKIN_RULES.ranks[id]];
  const items = {...garage.items};
  for (const [id, name] of Object.entries(SKIN_RULES.names)) if (items[id]) items[id] = {...items[id], name};
  for (const [id, rank] of Object.entries(SKIN_RULES.ranks)) if (items[id]) {
    const description = String(items[id].description || "").replace(/(#COLOR_[0-9a-f]{6}_)SS(?=级?_END)/i, `$1${rank}`);
    items[id] = {...items[id], quality: quality(id), description};
  }
  // A bag from an older server may still hold the second item: show it as the kept one.
  for (const [id, keep] of Object.entries(SKIN_RULES.same_skin)) if (items[keep]) items[id] = {...items[keep], itemId: Number(id)};
  // Tank cards (100 give the tank) are the "Mảnh …" items of the source tables.
  for (const [id, row] of Object.entries(items)) {
    const tank = row.type === 26 && row.reuse?.iReuseA === 1 && garage.tanks?.[row.reuse.iReuseB];
    if (tank) items[id] = {...row, name: `Thẻ ${tank.name}`,
      description: `Gom 100 thẻ đổi được tank ${tank.name}. Dùng 1 thẻ để chơi thử 1 ngày. Đã có tank thì bán 50 xu khóa mỗi thẻ.`};
  }
  garage.items = items;
  garage.skins = garage.skins.filter(row => !extra(row));
  garage.skinRules = true;
  const candidates = assets.presentation?.skinCandidates;
  if (candidates) assets.presentation = {...assets.presentation, skinCandidates: Object.fromEntries(Object.entries(candidates).map(
    ([tank, rows]) => [tank, rows.filter(row => !extra(row)).map(row => quality(row.itemId) ? {...row, quality: quality(row.itemId)} : row)]))};
  return assets;
}
