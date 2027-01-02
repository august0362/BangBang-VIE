// Skill texts whose original wording no longer matched the battle server.
// {…} marks a number. The registry applies them to the garage and to battle, for every skin.
const KIT = "#COLOR_f108e3_Kỹ năng_END#";
const PHYSICAL = " · #COLOR_ffae0d_Vật lý_END#", ENERGY = " · #COLOR_df84f3_Năng lượng_END#", TRUE = " · #COLOR_fff333_Chuẩn_END#";
const BULLET = " · Đạn bay";

function text(tags, parts, cooldown) {
  const body = parts.map(([title, ...lines]) =>
    [...(title ? [`#COLOR_ffd24a_◆ ${title}_END#`] : []), ...lines.map(line => "• " + line)].join("#ENTER#"));
  return [KIT + tags, ...body, `#COLOR_7fd8ff_Hồi chiêu: ${cooldown}_END#`].join("#ENTER##ENTER#")
    .replace(/\{(.+?)\}/g, "#COLOR_00ff00_$1_END#");
}

const skill = (ids, cooldownMs, tags, parts, cooldown = cooldownMs / 1000 + " giây") =>
  ({ids, cooldownMs, description: text(tags, parts, cooldown)});

const assassinPassive = [
  "#COLOR_ffd24a_◆ NỘI TẠI_END#",
  "• Không có đồng đội trong phạm vi #COLOR_00ff00_300_END#: sát thương gây ra tăng #COLOR_00ff00_25%_END#.",
  "• Hạ tank địch (người chơi hoặc bot): hồi ngay #COLOR_00ff00_100%_END# E và đủ 2 lượt R, tăng tốc chạy trong #COLOR_00ff00_2 giây_END#.",
  "• Hỗ trợ hạ tank địch: hồi 1 lượt R (tối đa 2) và giảm 50% thời gian hồi E còn lại.",
].join("#ENTER#");

export const correctedSkills = [
  // Điêu Thuyền
  skill([348301, 460301, 461301, 648301], 8000, ENERGY + BULLET, [
    ["", "Ném {3} quạt. Mỗi quạt gây {60%} công năng lượng khi bay đi và {180%} khi bay về. Sát thương lên công trình giảm {50%}.",
      "Mỗi lần ném chỉ tính mỗi địch một lần, dù trúng nhiều quạt hay cả hai chiều. Tính cả lính, bot, vật triệu hồi và robot.",
      "Mỗi địch giúp hồi {14%} E và {5%} R, tính theo toàn bộ thời gian hồi của từng chiêu sau khi áp dụng giảm hồi chiêu.",
      "Tối đa {6} địch mỗi lần ném, hồi tối đa {80%} E và {30%} R.",
      "Tích tối đa {3} lượt, mỗi lần dùng cách nhau {3 giây}."],
  ], "8 giây mỗi lượt"),
  // Ông già Noel
  skill([329301, 613301], 25000, BULLET, [
    ["", "Nhốt tank địch trong hộp quà có {6000} HP, tối đa {4 giây}. Đồng đội của mục tiêu có thể phá hộp để giải cứu sớm.",
      "Mục tiêu không thể di chuyển, bắn hoặc dùng kỹ năng. Thời gian hồi chiêu tạm dừng cho đến khi ra khỏi hộp.",
      "Đạn và kỹ năng của phe Noel đi xuyên qua hộp."],
  ]),
  // Sát Thủ
  {ids: [322101, 443101, 444101, 458101], cooldownMs: 0,
    description: "#COLOR_ffae0d_Vật lý_END##ENTER##ENTER#" + assassinPassive},
  skill([322201, 443201, 444201, 458201], 10000, "", [
    ["KÍCH HOẠT",
      "Sau thời gian mờ dần ngắn, tàng hình {8 giây} và tăng tốc chạy.",
      "Tấn công sẽ kết thúc tàng hình. Địch gần đó nhận cảnh báo.",
      "Rời tàng hình: {3 giây} đánh thường bạo kích x{1,5}, tăng tốc đánh và giảm {25%} sát thương phải nhận.",
      "Hạ tank địch hồi ngay E. Hỗ trợ hạ tank địch giảm {50%} thời gian hồi E còn lại.",
      "Bấm lại khi E sẵn sàng để ẩn thân thêm {8 giây} mà không lộ diện."],
  ], "10 giây (tính từ lúc bấm)"),
  {ids: [322401, 443401, 444401, 458401], cooldownMs: 0, battleFields: {iStackCount: 2, iStackCoolTime: 0},
    description: [
      KIT + PHYSICAL + TRUE + BULLET, "", assassinPassive, "",
      "#COLOR_ffd24a_◆ KÍCH HOẠT_END#",
      "• Bắn tên nỏ xuyên mục tiêu, gây #PH_125%_IC# sát thương #COLOR_ffae0d_Vật lý_END# lên mọi địch trên đường và gắn ấn ký Sát Thủ.",
      "• Gây thêm #COLOR_00ff00_25%_END# sát thương lên mục tiêu có ấn ký.",
      "• Đòn đánh thường đầu tiên trúng sẽ làm choáng #COLOR_00ff00_1_END# giây và hồi #PH_150%_IC# HP.",
      "• Ấn ký tồn tại #COLOR_00ff00_3_END# giây, giảm #COLOR_00ff00_50%_END# hồi phục và tốc độ của mục tiêu. Khi hết, mục tiêu chịu #COLOR_fff333_sát thương chuẩn_END# bằng #COLOR_00ff00_20%_END# HP đã mất.",
      "",
      "#COLOR_fb0404_Tích tối đa 2 lượt. Hạ tank địch hồi đầy cả 2 lượt. Hỗ trợ hồi 1 lượt. Không tự hồi theo thời gian._END#",
    ].join("#ENTER#")},
  // Groot
  skill([416401, 606401], 8000, ENERGY, [
    ["NỘI TẠI · NHỊP ĐẬP",
      "Bị đánh khi còn dưới {80%} máu: hồi ngay {5%} máu tối đa và xóa mọi hiệu ứng xấu.",
      "Trong {3 giây} sau đó, tăng {25%} tốc chạy và hồi {2%} máu tối đa mỗi giây.",
      "Kích hoạt tối đa một lần mỗi {10 giây}."],
    ["KÍCH HOẠT",
      "Trong {5 giây}, tăng {25%} tốc chạy và hút máu địch trong tầm {192}.",
      "Mỗi {0,5 giây}, gây {42%} công năng lượng lên từng địch và hồi máu bằng {26%} công năng lượng.",
      "Mỗi lần trúng, địch mất {5%} giáp và công trong {2 giây}, Groot nhận đúng phần đó. Cộng dồn tối đa {10} lần."],
  ], "8 giây, tính từ khi hết chiêu"),
  skill([416301, 606301], 30000, ENERGY + TRUE, [
    ["",
      "Sau {1 giây}, tạo một khu vực tồn tại {4 giây} tại điểm chỉ định."],
    ["KHI KHU VỰC MỞ RA",
      "Đồng đội ở trong hồi máu bằng {195%} công năng lượng. Trong {1,5 giây}, sát thương kỹ năng họ chịu sẽ biến thành máu.",
      "Địch ở trong chịu {247%} công năng lượng, mất giáp cộng thêm và hiệu ứng giảm sát thương."],
    ["KHI ĐỨNG TRONG KHU VỰC",
      "Đồng đội tăng {25%} tốc đánh và tốc độ đạn.",
      "Địch không thể nhận thêm giáp hay hiệu ứng giảm sát thương.",
      "Địch di chuyển quá {360} trong {2 giây} sẽ chịu sát thương chuẩn bằng {25%} máu hiện tại, bị câm lặng {2 giây} và chậm {100%}, giảm dần."],
  ]),
  // Hồ Lô
  skill([311401], 8000, ENERGY, [
    ["NỘI TẠI · ĐỒNG SINH CỘNG TỬ",
      "Mỗi {3 giây}, bản thân và đồng đội trong tầm {360} hồi máu bằng {50%} công năng lượng."],
    ["KÍCH HOẠT",
      "Đặt một Tháp Hồ Lô có {50%} máu tối đa của Hồ Lô. Tháp mất {2%} máu mỗi giây và tồn tại tối đa {10 giây}.",
      "Mỗi giây, tháp bắn địch gần nhất trong tầm {360}, gây {50%} công năng lượng và làm chậm {25%} trong {2 giây}.",
      "Bắn trúng liên tục làm địch chậm dần, tối đa {45%}.",
      "Tháp làm lộ địch tàng hình trong tầm {480}."],
  ]),
  // Ghost Rider
  skill([312401, 623401, 923401], 6000, ENERGY + TRUE, [
    ["NỘI TẠI · SỨ GIẢ ĐỊA NGỤC",
      "Khi chịu đòn chí tử, Ghost Rider không chết mà hóa thành Sứ Giả Địa Ngục với {150%} máu tối đa. Có thể kích hoạt lại sau {10 giây}.",
      "Ở dạng này, không thể tấn công hay được hồi máu, nhưng miễn khống chế và tăng {50%} tốc chạy.",
      "Mỗi {0,3 giây}, thiêu địch ở gần: gây {75%} công năng lượng và làm chậm {50%}.",
      "Mỗi lần thiêu trúng nhận một Tro Tàn, giữ trong {4 giây}. Đủ {10} Tro Tàn thì sống lại với số máu đang có cộng {50%} máu tối đa.",
      "Nếu bị hạ ở dạng này, tự tung Lửa Địa Ngục. Mỗi lần đã thiêu trúng làm địch chịu thêm {10%}, tối đa {100%}."],
    ["KÍCH HOẠT · LỬA ĐỊA NGỤC",
      "Địch trong tầm {192} chịu {221%} công năng lượng và sát thương chuẩn bằng {15%} máu đã mất, đồng thời bị chậm {50%} trong {2 giây}.",
      "Nếu gây sát thương, giảm {2 giây} hồi chiêu này."],
  ]),
  // Pikachu
  skill([321401, 621401], 6000, ENERGY + BULLET, [
    ["NỘI TẠI · ẤN KÝ DẪN ĐIỆN",
      "Đánh thường trúng địch gắn một tầng Ấn Ký Dẫn Điện trong {4 giây}.",
      "Đủ {5} tầng: địch bị choáng {0,75 giây} và chịu sát thương năng lượng bằng {10%} máu tối đa.",
      "Trong {2 giây} đó, địch còn chịu thêm {25%} sát thương và nhận ít hơn {50%} hồi máu và khiên.",
      "Địch mang Ấn Ký không thể tàng hình.",
      "Đánh thường không nhận hiệu ứng liên xạ và tán xạ."],
    ["KÍCH HOẠT",
      "Phóng phi tiêu sét xuyên qua địch, gây {155%} công năng lượng và gắn một tầng Ấn Ký.",
      "Làm chậm {50%} trong {2 giây}, giảm dần.",
      "Mỗi địch trúng giảm {1 giây} thời gian hồi lượt.",
      "Tích tối đa {2} lượt, cách nhau {1 giây}."],
  ], "6 giây mỗi lượt"),
  // Bí Ngô Vương
  skill([327401, 427401], 10000, ENERGY + BULLET, [
    ["NỘI TẠI · HỒN MA",
      "Mỗi khi một tank địch bị hạ, gọi một Hồn Ma có {50%} máu tối đa của Bí Ngô Vương.",
      "Hồn Ma đánh địch ở gần, gây {50%} công năng lượng và làm chậm {25%} trong {1,5 giây}. Đánh liên tục làm địch chậm dần, tối đa {50%}.",
      "Hồn Ma mất {12,5%} máu mỗi giây. Khi biến mất, nó nổ và gây {150%} công năng lượng.",
      "Mỗi đội chỉ một Bí Ngô Vương kích hoạt được."],
    ["KÍCH HOẠT",
      "Trong {5 giây}, gọi {10} hồn ma lần lượt lao vào địch gần nhất trong tầm {600}.",
      "Mỗi con gây {65%} công năng lượng và hồi {5%} máu đã mất cho Bí Ngô Vương."],
  ], "10 giây, tính từ khi hết chiêu"),
  // Medusa
  skill([333401], 10000, ENERGY, [
    ["NỘI TẠI · NGUYỀN RỦA",
      "Đánh thường hoặc kỹ năng trúng địch: lấy {5} năng lượng và gắn một tầng Nguyền Rủa trong {2 giây}.",
      "Mỗi tầng giảm {10%} xuyên giáp của địch, tối đa {5} tầng.",
      "Đủ {5} tầng sẽ hóa đá địch {0,5 giây}.",
      "Năng lượng tối đa {150}, tự hồi {10} mỗi {3 giây}."],
    ["KÍCH HOẠT",
      "Sau {0,5 giây}, địch trong hình quạt phía trước, tầm {480}, bị hóa đá {1 giây} và chịu {187%} công năng lượng."],
  ]),
  // Edwina
  skill([341401, 442401], 10000, "", [
    ["NỘI TẠI",
      "Đánh thường trúng địch hồi {5} năng lượng.",
      "Rời giao tranh {5 giây}: mỗi giây hồi {3%} máu tối đa và {5} năng lượng."],
    ["KÍCH HOẠT",
      "Lướt {336} theo hướng chỉ định và gọi vỏ kiếm trong {2,5 giây}.",
      "Vỏ kiếm chặn mọi viên đạn bắn vào Edwina và tăng {25%} tốc chạy.",
      "Mỗi {0,5 giây}, hồi {3%} máu tối đa và {10} năng lượng."],
  ]),
  // Bò Cạp Độc
  skill([343401, 449401, 473401], 8000, ENERGY, [
    ["NỘI TẠI · NỌC ĐỘC",
      "Đánh thường và chiêu này trúng địch gắn một tầng độc trong {5 giây}, tối đa {10} tầng.",
      "Độc gây sát thương mỗi giây, càng nhiều tầng càng mạnh: {10%} công năng lượng ở 1 tầng, {24%} ở 5 tầng, {75%} ở 10 tầng.",
      "Hồi máu bằng {50%} sát thương độc gây ra.",
      "Địch trúng độc gây ít hơn {20%} sát thương lên Bò Cạp Độc."],
    ["KÍCH HOẠT",
      "Phun độc {5} lần vào hình quạt phía trước, tầm {480}. Mỗi lần gây {58%} công năng lượng."],
  ]),
  // Mikasa
  skill([352201, 474201, 475201], 4000, PHYSICAL, [
    ["",
      "Tốn {50} năng lượng để bắn móc. Nếu móc trúng tường hoặc công trình, Mikasa lao tới đó.",
      "Khi lao, gây {100%} công vật lý lên địch trên đường, làm chậm {50%} trong {2 giây} và miễn khống chế.",
      "Móc trúng cũng giảm {50%} sát thương kỹ năng nhận vào trong {2 giây}.",
      "Dùng Lốc Kiếm (Space) trong {1 giây} sau khi móc trúng để gây {gấp đôi} sát thương. Dùng được cả khi đang lao.",
      "Tích tối đa {3} lượt, cách nhau {1,5 giây}."],
  ], "4 giây mỗi lượt"),
  // Thủy Tinh
  skill([353101, 477101, 478101], 6000, ENERGY, [
    ["NỘI TẠI · THỦY TINH THỊNH NỘ",
      "Đánh thường trúng địch gắn một ấn ký trong {4 giây}. Mỗi ấn ký giảm {10%} tốc đánh.",
      "Đủ {5} ấn ký sẽ đóng băng địch {2 giây}. Trong {4 giây} kể từ lúc đó, địch không bị gắn thêm.",
      "Đánh thường không nhận hiệu ứng liên xạ và tán xạ."],
    ["NỘI TẠI · BĂNG PHONG TÂM",
      "Khi chịu đòn chí tử, Thủy Tinh không chết mà đóng băng bản thân {2 giây}: miễn sát thương và khống chế, hồi {15%} máu tối đa.",
      "Dùng kỹ năng để thoát sớm. Kích hoạt tối đa một lần mỗi {15 giây}."],
    ["KÍCH HOẠT",
      "Gây {175%} công năng lượng lên địch trong vùng chỉ định và gắn một ấn ký.",
      "Địch đang bị đóng băng chịu thêm {225%} công năng lượng và {15%} máu đã mất, đồng thời chiêu này hồi lại ngay. Mỗi lần đóng băng chỉ tính một lần."],
  ]),
  // Kiếm Thần
  skill([355301, 483301, 484301], 25000, PHYSICAL + TRUE, [
    ["",
      "Phi Kiếm khóa mọi tank địch trong tầm {1200}. Sau {1,5 giây}, kiếm chém xuống gây {100%} công vật lý và sát thương chuẩn bằng {15%} máu đã mất.",
      "Nếu địch đã trúng E trong {10 giây} trước đó, phần công vật lý tăng lên {300%}.",
      "Năng lượng càng cao, phần công vật lý càng mạnh, tối đa thêm {25%}.",
      "Mỗi tank chỉ bị một Phi Kiếm khóa cùng lúc."],
  ]),
  skill([355401, 483401, 484401], 10000, PHYSICAL, [
    ["NỘI TẠI",
      "Khi có địch trong tầm {360}, tăng {25%} tốc chạy.",
      "Di chuyển để tích năng lượng, tối đa {100}. Đứng yên {2 giây} sẽ mất hết.",
      "Năng lượng càng cao, đánh thường, Space và R càng mạnh, tối đa thêm {25%}. Riêng E mạnh thêm tối đa {50%}."],
    ["KÍCH HOẠT",
      "Hồi ngay {50} năng lượng, xóa mọi hiệu ứng xấu và tăng {100%} tốc chạy trong {3 giây}, giảm dần.",
      "Đẩy lùi địch ở gần và gây {100%} công vật lý. Chúng gây ít hơn {25%} sát thương lên Kiếm Thần trong {3 giây}.",
      "Dùng được cả khi đang bị khống chế."],
  ]),
  // Doctor Strange
  skill([357201, 487201, 488201], 8000, ENERGY, [
    ["",
      "Dịch chuyển tối đa {600} và để lại một phân thân. Địch ở gần điểm đến chịu {163%} công năng lượng.",
      "Trong {3 giây} sau đó, mỗi {0,75 giây} gây {50%} công năng lượng lên địch ở gần. Địch đứng trong Lĩnh Vực Phép Thuật chịu gấp đôi.",
      "Sau {1 giây}, bấm E lần nữa để quay về chỗ phân thân. Không bấm thì không quay về.",
      "Phân thân tồn tại tối đa {5 giây} hoặc đến khi bị phá hủy."],
  ]),
  // Gilgamesh
  skill([362401, 497401, 602401], 8000, "", [
    ["NỘI TẠI · KHÓA THẦN",
      "Khi kỹ năng trúng cùng một địch {7} lần trong {2 giây}, địch bị chậm {50%} trong {2 giây}."],
    ["KÍCH HOẠT",
      "Trong {4 giây}, nhận khiên bằng {20%} máu tối đa, tăng {15%} công và {40%} tốc chạy."],
  ]),
  // Star Lord
  skill([364401, 601401, 605401], 8000, ENERGY, [
    ["NỘI TẠI",
      "Đánh thường gây {150%} công năng lượng, đạn bay nhanh hơn {50%}.",
      "Mỗi lần đánh thường trúng tăng {5%} tốc đánh trong {2 giây}, cộng dồn tối đa {5} lần.",
      "Mọi sát thương đều thiêu đốt địch {2 giây}. Mỗi tầng gây {10%} công năng lượng mỗi giây và làm chậm {10%}, tối đa {4} tầng."],
    ["KÍCH HOẠT",
      "Nhảy tới điểm chỉ định trong tầm {408}. Khi đang bay, không thể bị chọn làm mục tiêu.",
      "Địch quanh chỗ nhảy lên chịu {139%} công năng lượng và bị đẩy lùi.",
      "Địch quanh chỗ đáp xuống chịu {168%} công năng lượng."],
  ]),
  // Hoa Mộc Lan
  skill([374401, 674401], 6000, PHYSICAL, [
    ["NỘI TẠI · TINH THÔNG KIẾM THUẬT",
      "Đánh trúng cùng một địch {5} lần liên tiếp: gây thêm sát thương vật lý bằng {8%} máu tối đa của địch và câm lặng {1 giây}.",
      "Địch cũng bị giảm {75%} tốc chạy và tốc đánh trong {2 giây}, giảm dần.",
      "Đánh thường không nhận hiệu ứng liên xạ và tán xạ."],
    ["NỘI TẠI · NỮ ANH HÙNG",
      "Trong lúc dùng kỹ năng, miễn khống chế và giảm {75%} sát thương nhận vào.",
      "Tinh Thông Kiếm Thuật cũng kích hoạt hiệu ứng này trong {1,25 giây}."],
    ["LẦN 1 · LIỆT KHÔNG TRẢM",
      "Đại kiếm rơi xuống điểm chỉ định, gây {134%} công vật lý, làm chậm {50%} trong {2 giây} và đánh dấu địch.",
      "Kiếm cắm lại {4 giây}, mỗi giây gây {67%} công vật lý và làm chậm địch ở gần."],
    ["LẦN 2 · PHÁ KHUNG TRẢM",
      "Nếu lần 1 trúng địch, có {2 giây} để bấm R lần nữa.",
      "Lao vào địch bị đánh dấu ít máu nhất, gây {162%} công vật lý lên mọi địch trên đường, đẩy lùi và làm chậm {50%} trong {1 giây}.",
      "Không gây sát thương lên công trình."],
  ]),
  // Kirito
  skill([371401, 612401], 8000, PHYSICAL, [
    ["NỘI TẠI · TỨ PHƯƠNG TRẢM",
      "Kỹ năng trúng địch: trong {2 giây}, tăng {50%} tốc chạy và đi xuyên qua xe khác.",
      "Đòn đánh thường kế tiếp trong {3 giây} tung thêm {4} kiếm khí ra hai bên và phía sau.",
      "Mỗi kiếm khí gây {75%} công vật lý và hồi máu bằng {25%} sát thương gây ra.",
      "Kiếm khí trúng địch có {50%} tỉ lệ làm choáng {0,75 giây}. Mỗi đòn chỉ xét một lần cho mỗi địch.",
      "Mỗi lần kiếm khí gây sát thương, xuyên giáp vật lý tăng {10%} trong {5 giây}. Cộng dồn tối đa {10} lần."],
    ["NỘI TẠI · Ý CHÍ BẤT KHUẤT",
      "Khi trúng đòn chí tử, chặn đòn đó, hồi xong ngay chiêu E và R, rồi miễn mọi sát thương trong {1,5 giây}.",
      "Kích hoạt tối đa một lần mỗi {30 giây}."],
    ["KÍCH HOẠT",
      "Biến mất trong chốc lát rồi lao xuống điểm chỉ định trong tầm {360}.",
      "Gây {127%} công vật lý và trói chân địch trong vùng {1 giây}."],
  ]),
  // Shadowblade
  skill([383401], 10000, ENERGY, [
    ["NỘI TẠI",
      "Vào trận với {100} năng lượng, mất {5} mỗi giây. Đánh thường trúng địch hồi {5}.",
      "Mỗi {10} năng lượng tăng {5%} sát thương và {5%} tốc chạy.",
      "Hạ gục: giảm {15%} hồi chiêu mọi kỹ năng, hồi {15%} máu và {15} năng lượng. Hỗ trợ chỉ nhận {5%} và {5}."],
    ["KÍCH HOẠT",
      "Gây {150%} công năng lượng lên địch trong tầm {216} và xích chúng trong {3 giây}.",
      "Địch bị xích chịu {50%} công năng lượng mỗi giây và gây ít hơn {25%} sát thương lên Shadowblade.",
      "Địch chạy xa quá {300} sẽ bị kéo lại một đoạn, chậm {50%} trong {1,5 giây}, rồi xích đứt.",
      "Nếu gây sát thương, trong {2 giây} đánh thường của địch sẽ hồi máu cho Shadowblade thay vì gây sát thương."],
  ]),
  // Chu Du
  skill([388401], 6000, ENERGY, [
    ["NỘI TẠI",
      "Năng lượng tối đa {100}, tự hồi {10} mỗi {3 giây}.",
      "Kỹ năng trúng địch giảm {5%} tốc chạy, sát thương vật lý và hồi máu của địch trong {2 giây}, cộng dồn tối đa {25%}.",
      "Địch còn bị thiêu đốt {2 giây}: mỗi giây chịu sát thương năng lượng bằng {2,5%} máu đã mất. Lửa lan sang địch ở gần.",
      "Hạ gục hoặc hỗ trợ: giảm {5%} hồi chiêu mọi kỹ năng, hồi {15} năng lượng và bỏ qua thêm {5%} giáp năng lượng của địch. Cộng dồn tối đa {5} lần, mất khi chết."],
    ["KÍCH HOẠT",
      "Phun lửa về phía con trỏ, mỗi giây gây {125%} công năng lượng và tốn {25} năng lượng. Địch ở cuối ngọn lửa chịu thêm {50%}.",
      "Trong lúc phun, miễn khống chế, tăng dần tốc chạy từ {50%} đến {90%} và hồi máu bằng {25%} sát thương gây ra.",
      "Địch trúng lửa gây ít hơn {25%} sát thương lên Chu Du trong {3 giây}.",
      "Bấm lại để dừng. Bị câm lặng sẽ ngắt chiêu."],
  ], "6 giây, tính từ khi hết chiêu"),
  // Quan Vũ
  skill([331221, 412221, 415221], 6000, PHYSICAL, [
    ["NỘI TẠI",
      "Gây thêm {25%} sát thương lên địch dưới {50%} máu.",
      "Trảm sát bằng Space: hồi ngay {25%} máu đã mất, hồi chiêu E và R, Space chỉ còn hồi {1,5 giây}."],
    ["KÍCH HOẠT",
      "Gây {150%} công vật lý lên địch trong bán kính {240}, làm chậm {50%} trong {1,5 giây}.",
      "Nếu trúng địch: E hồi nhanh hơn {1 giây}, bản thân giảm {50%} sát thương kỹ năng nhận vào trong {1,5 giây}.",
      "Tích tối đa {3} lượt, mỗi lần dùng cách nhau {1,5 giây}."],
  ], "6 giây mỗi lượt"),
];
