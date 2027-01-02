// Bag items whose original name or text does not match what this game does with them.
const NO_USE = "Vật phẩm sưu tầm: bản này chưa có chỗ dùng hoặc đổi.";
const noTank = name => `Nguyên liệu lên cấp 6 của ${name}. Tank này chưa có trong game nên chưa dùng được.`;

export const ITEM_TEXTS = {
  2004062: {name: "Trứng Vui Vẻ (Nhỏ)", description: "Quà hạng 2–3 Giải Đấu Vui Vẻ. 1% nhận 188 Xu khóa, 89% nhận thẻ tank, 10% nhận nguyên liệu."},
  2004063: {name: "Trứng Vui Vẻ (Lớn)", description: "Quà hạng 1 Giải Đấu Vui Vẻ. 1% nhận 1.888 Xu khóa, 89% nhận thẻ tank, 10% nhận nguyên liệu."},
  2003161: {name: "Huy Chương May Mắn", description: NO_USE},
  2004051: {description: NO_USE},
  3000151: {description: "Cần 100 phiếu để nâng một tank từ cấp 5 lên cấp 6 (màn Tank → Nâng cấp). Chưa đổi phiếu lấy skin được."},
  3000318: {description: NO_USE},
  3000319: {description: NO_USE},
  3205526: {description: NO_USE},
  4010000: {description: "Bản này chưa có chỗ ghép mảnh nên mảnh chưa dùng được."},
  4020001: {description: "Bản này chưa có chỗ ghép mảnh nên mảnh chưa dùng được."},
  8000009: {name: "Thẻ Quay Skin", description: "Bản này chưa có vòng quay skin nên thẻ chưa dùng được. Skin mua ở Cửa hàng → Skin."},
  3000201: {description: noTank("Iron Man")},
  3000208: {description: noTank("Teddy")},
  3000210: {description: noTank("Pea Shooter")},
  3000229: {description: noTank("Superman")},
  3000236: {description: noTank("Minion")},
  3000252: {description: noTank("Baymax")},
  3001011: {description: noTank("Thạch Thần")},
  3001013: {description: noTank("Tsubasa")},
};

export function correctItems(items) {
  for (const [id, text] of Object.entries(ITEM_TEXTS)) if (items?.[id]) items[id] = {...items[id], ...text};
}

// Where an item without an "open" button is used. Boxes and items that explain it themselves get nothing.
const GUILD_CARDS = [2600003, 2600006, 2600007];
export function itemUse(id, type) {
  if (ITEM_TEXTS[id]) return "";
  if (GUILD_CARDS.includes(id)) return "Không cần mở: dùng ở màn Guild.";
  if (type === 27 && id >= 3000000 && id < 3002000) return "Không cần mở: dùng ở màn Tank để nâng cấp tank.";
  return type >= 37 && type <= 41 ? "Không cần mở: dùng ở màn Trợ thủ." : "";
}

// "Mở trong Túi" of the gift panel: the bag opens with this item already selected.
let focused = 0;
export const focusBagItem = id => { focused = Number(id) || 0; };
export function takeBagFocus() {
  const id = focused;
  focused = 0;
  return id;
}
