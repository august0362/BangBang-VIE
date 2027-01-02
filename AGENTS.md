# Bang Bang VIE: hướng dẫn cho trợ lý AI

Trả lời người dùng bằng tiếng Việt.

## Tìm code: hỏi bản đồ trước, đọc file sau

`graphify-out/` là bản đồ code của project (chỉ có trên máy, không lên GitHub). Hỏi nó trước khi quét cả thư mục, đỡ tốn token:

| Cần gì | Lệnh |
|---|---|
| Phần nào lo việc này | `graphify query "ready check room queue" --budget 800` (từ khoá tiếng Anh như trong code) |
| Một hàm hay lớp nối với gì | `graphify explain "PantherActions"` |
| Sửa chỗ này thì ảnh hưởng đâu | `graphify affected "RoomHub"` |
| Hai phần nối với nhau thế nào | `graphify path "RoomHub" "PantherActions" --undirected` |

- Kết quả chỉ để biết mở file nào, dòng nào. Vẫn phải đọc code thật trước khi sửa.
- Thêm, xoá hay đổi tên file, hàm xong thì chạy `python -B -X utf8 tools/code_map.py` (khoảng 35 giây, không tốn token).
- Bản đồ không có các bundle một dòng (`main-*.js`, `ui_asset_registry-*.js`, `battle_view-*.js`…), ảnh và dữ liệu.
  Với bundle, tìm một đoạn ngắn quanh từ khoá, không in cả dòng.
- Người đọc thì mở `graphify-out/system_map.html`: module, dòng dữ liệu từng bước, mô tả tiếng Việt và tiếng Anh.
  Thêm module hay đổi cách dữ liệu đi thì sửa `tools/system_map/content.json`, rồi chạy
  `python -B -X utf8 tools/system_map/build.py` (1 giây). `graph.html` là bản vẽ từng hàm của Graphify.

## Khi người dùng bảo "deploy" (hoặc "đẩy lên server", "đưa lên", "cập nhật server")

Một lệnh lo cả asset (CDN R2 và server) lẫn code game. Không tự ghép các bước bằng tay.

1. `python -B -X utf8 tools/deploy.py --check` để xem sẽ đưa gì lên. Lệnh này không ghi gì.
2. Đọc danh sách file. Có file lạ không thuộc việc đang làm thì hỏi người dùng trước.
3. `python -B -X utf8 tools/deploy.py --yes -m "Tóm tắt thay đổi bằng tiếng Việt"`
4. Chỉ báo xong khi thấy dòng `DEPLOY XONG`. Thấy `DỪNG:` thì báo đúng lý do đó.

Game sẽ khởi động lại, ai đang trong trận sẽ bị ngắt. Mỗi lần chạy mất vài phút, nên chạy ngầm.

**Trước khi deploy, xem có ai khác đang làm trong thư mục này không** (Codex, Antigravity, cửa sổ Claude khác).
Lệnh deploy đưa lên **mọi** thay đổi trong thư mục, kể cả phần người khác đang làm dở, cả code lẫn `assets/`.
- Xem file nào vừa được sửa trong vài phút qua. Có thì hỏi người dùng: chờ bên đó xong, hay chỉ đưa phần đã xong.
- Chỉ đưa phần đã xong thì deploy từ một bản sao riêng, có `assets/` riêng. Không dùng chung `assets/` với thư mục
  này: ngày 2026-12-27 bản dịch đang làm dở trong `assets/` đã làm hỏng test giữa lúc deploy.
  Ảnh có thể dùng hard link cho nhanh, nhưng file `.json` phải chép thật: có công cụ ghi đè tại chỗ, bản sao đổi theo.
- Đang deploy thì không sửa file trong thư mục này. Code hay asset đổi giữa chừng thì lệnh tự dừng.

**Lệnh tự làm nhanh, không cần bỏ bước nào:** ảnh không đổi thì dùng lại hash đã nhớ
(`runtime/asset-hash-cache.json`, xoá đi thì lần sau đọc lại hết). Test đã đạt với đúng code và asset đó trong 2 giờ
qua thì không chạy lại, nên chạy `--check` rồi `--yes` không mất gấp đôi thời gian.

| Lệnh dừng vì | Cách xử lý |
|---|---|
| Chưa có khoá R2 | Có ảnh mới thì mới cần. Người dùng tự chạy `deploy.bat --setup-cdn` một lần trên mỗi máy, các lần sau tự động. Khoá chỉ nằm ở `~/.bangbang-vie/r2.env` trên máy đó, không đưa lên server hay GitHub. Không hỏi xin khoá trong chat. |
| Code hoặc file trong `assets/` bị sửa trong lúc deploy | Có người khác đang làm. Đọc trong thông báo xem đã đưa gì lên chưa, chờ bên đó xong rồi deploy lại. |
| Server có file khác bản đã deploy | Chép phần sửa đó vào project trước. `--overwrite-server` chỉ khi người dùng đồng ý bỏ. |
| Ảnh tự làm chưa sẵn sàng | Chạy `tools/art.py`, sửa theo lỗi nó nêu. |
| Test hỏng | Sửa lỗi. Không dùng `--skip-tests` nếu người dùng không yêu cầu. |
| GitHub có bản mới hơn | `git pull` rồi deploy lại. |

**Quay về bản cũ:** `git revert <commit>` rồi deploy như thường. Server giữ 10 bản backup code và
database gần nhất ở `/opt/bangbang-vie/.deploy/backups`.

## Khi thêm hoặc sửa ảnh, hiệu ứng, icon, âm thanh cho tank

Ảnh tự làm chỉ có một đường vào game:

`art_src/` (ảnh gốc) → `tools/art.py` (nén, đặt tên, ghi danh mục) → `art()` trong bundle → duyệt → deploy.

**Không làm tay:** bỏ ảnh vào `client/dist/` hay `assets/html5/assets/custom/`, tự nén, tự ghi mã băm, tự thêm
`?v=` cho ảnh, sửa `art_data.js` hay `custom_art_catalog.json`. `tools/deploy.py` dừng nếu ảnh nằm sai chỗ.

### Các bước

1. **Tạo bộ ảnh mới** (sửa ảnh có sẵn thì bỏ qua): `python -B -X utf8 tools/art.py --new <tên_bộ> --tank <mã tank>`.
   Lệnh tự điền các skin của tank vào `pack.json`.
2. **Bỏ ảnh gốc** (PNG nền trong suốt, MP3, WAV, OGG) vào `art_src/<tên_bộ>/`. Sửa ảnh thì ghi đè file gốc ở đó.
   Tên bộ và tên file chỉ dùng chữ thường không dấu, số, gạch dưới.
3. **Ghi skin nào dùng ảnh nào** trong `art_src/<tên_bộ>/pack.json`. Mỗi skin chỉ lấy ảnh của nó:
   ```json
   {"tanks": {"10000077": {"593": ["*_base.png"], "10642": ["*_hawk.png", "hit.mp3"]}},
    "later": ["thu_nghiem_*"], "quality": 90}
   ```
   | Mục | Ý nghĩa |
   |---|---|
   | `tanks` | Mã tank → mã skin → tên file. Tải nền từ lúc chọn tank, có trên CDN và server. |
   | `later` | Không bắt buộc. Ảnh chưa skin nào trong `tanks` dùng: chỉ tải khi cần, chỉ có trên server. |
   | `quality` | Không bắt buộc, mặc định 90. Giảm khi skin quá nặng, rồi xem lại hình. |
4. **Đóng gói:** `python -B -X utf8 tools/art.py`. Chỉ đi tiếp khi thấy `ẢNH XONG`. Thấy `DỪNG:` thì sửa đúng lỗi được nêu.
5. **Gọi trong bundle của tank** (`client/dist/bundles/<tank>.js`): `import {art, artSheet} from "./art.js?v=1";`
   - Icon, ảnh đơn, âm thanh: `art("zoro/icon_e2_base.png")`. Luôn gọi bằng tên file gốc, dù file gửi đi là WebP.
   - Hoạt ảnh nhiều khung: `artSheet("zoro/wave_base.png", {cols: 6, count: 6, w: 348, h: 414, anchor: [174, 207], fps: 24})`.
     `w`, `h` là cỡ một khung; `anchor` là điểm của khung đặt trúng mục tiêu.
   - Chỉ thay ảnh, giữ nguyên tên, cỡ và số khung thì không cần sửa code.
   - Sửa bundle thì tăng `?v=` của bundle đó ở **mọi** nơi import nó và trong `client/dist/index.html`.
6. **Kiểm tra** theo mục dưới, rồi **cho người dùng duyệt hình**.
7. **Ghi một dòng nhật ký** vào `docs/ASSET_CHANGELOG.md` (file này chỉ có trên máy, không lên GitHub).
8. **Deploy** theo mục đầu file, chỉ khi người dùng yêu cầu.

Giới hạn: mỗi skin tối đa 6 MB sau khi nén, mỗi cạnh ảnh tối đa 4096 điểm.

### Đổi hiệu ứng theo skin: không lấn sang tank khác

Mọi tank đi chung một chỗ vẽ hiệu ứng trong `ui_asset_registry-*.js`, hàm của từng tank được hỏi lần lượt.
Hàm của một tank **chỉ được trả kết quả cho hiệu ứng của chính nó** (so mã hiệu ứng `nBulletId`), còn lại trả `null`.
Mẫu đúng: `OWN_EXHIBITS` trong `zoro.js`.

Lỗi thật ngày 2026-12-27: `zoroSkillFx` trả màu gốc cho cả hiệu ứng của Dương Tiễn, nên skin Ma Vương và skin vàng
mất màu Cắm Thương và nhát 2 của R. Test từng tank vẫn đạt. Vì vậy khi thêm hàm loại này, viết test gọi theo đúng
thứ tự trong registry với tank khác, như trong `tests/duong_tien_r_ulti.test.mjs`.

### Kiểm tra trước khi đưa duyệt

1. `python -B -X utf8 tools/test_art.py` và `node --test "tests/*.test.mjs"` đều đạt.
2. Vào trận thật trên máy, dùng **từng chiêu với từng skin** đã sửa: đúng màu, đúng cỡ, đúng hướng, console không có lỗi.
3. Có sửa chỗ dùng chung (`ui_asset_registry-*.js`, `battle_view-*.js`, `art.js`) thì thử thêm ít nhất một tank khác
   có hiệu ứng tự làm. Kakashi chép được chiêu của tank đó thì thử cả bản chép.
4. Có sửa server thì làm thêm phần kiểm tra trong `docs/ASSET_CHANGELOG.md`.
5. Nói rõ với người dùng phần nào đã xem trong trận, phần nào chưa.

### Lỗi thường gặp

| Hiện tượng | Nguyên nhân và cách xử lý |
|---|---|
| `Thiếu ảnh <tên>` khi mở game | Tên trong `art()` sai, hoặc chưa chạy `tools/art.py`. |
| `chưa ghi skin nào dùng …` | Thêm file đó vào `tanks` hoặc `later` trong `pack.json`. |
| `file thừa` | Có file bỏ tay vào thư mục sinh ra. Chuyển ảnh gốc sang `art_src/<tên_bộ>/`. |
| `nặng … MB` | Giảm số khung, cỡ khung hoặc `quality`. |
| Skin ra sai màu | Hàm của tank khác trả lời thay, xem mục trên. Hoặc thiếu mã skin trong bảng màu của tank. |
| Vào trận chậm | Đo trong trận thật xem file nào được tải và tải lúc nào, rồi mới kết luận. Dung lượng trên đĩa không nói lên điều đó. |

## Khi thêm hoặc sửa chữ trong game (tiếng Việt và tiếng Anh)

Code và dữ liệu luôn viết bằng tiếng Việt. Khi người chơi chọn English, `client/dist/entry/lang.js` thay chữ lúc hiển thị,
lấy từ `lang/en/*.json`. Câu chưa dịch thì vẫn hiện tiếng Việt, nên thêm hay sửa câu nào thì dịch luôn câu đó:

1. Thêm dòng `{"vi": "…", "en": "…"}` vào file phù hợp trong `lang/en/`. Viết câu bình thường, số được tự nhận ra.
   Câu có phần thay đổi thì dùng `{a}`, `{b}`. Tiếng Anh viết câu ngắn, từ thông dụng, vì người chơi học qua đó.
2. Ảnh có chữ Việt: bỏ bản tiếng Anh vào `art_src/english/`, chạy `tools/art.py`, rồi ghi cặp ảnh vào `lang/en/images.json`.
3. Chạy `python -B -X utf8 tools/english.py`, chỉ đi tiếp khi thấy `TIẾNG ANH XONG`.
4. Lời nhiệm vụ, thành tựu, danh hiệu sửa ở `server/bangbang/gameplay/data/mission_texts.json`.
5. Chạy `tools/test_english.py` và `tests/english.test.mjs`. Trong trình duyệt, `bbLang.missing()` liệt kê câu đã hiện mà chưa dịch.

## Quy tắc chung

- Chỉ commit, push, deploy khi người dùng yêu cầu.
- Không ghi đè `config/server_profile.json` trên server.
- Không đưa `data/`, `access.key`, mật khẩu hay khoá lên GitHub.
- Sửa asset, buff, chiêu hay mô tả: làm theo `docs/ASSET_CHANGELOG.md` và ghi thêm một dòng nhật ký.
- Sửa ảnh có sẵn trong `assets/` thì đặt tên file mới (ảnh từ `art_src/` đã tự đổi tên). Trình duyệt giữ bản cũ của file trùng tên tới một năm.
