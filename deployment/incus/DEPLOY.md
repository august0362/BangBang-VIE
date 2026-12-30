# BangBang Linux / Incus Staging & Rollback Guide

## Bang Bang VIE trên máy chủ `100.91.2.29`

- Kết nối bằng `ssh ubuntu@100.91.2.29`. Kiểm tra `incus list` và chọn container `bangbang`.
- Đưa `client/dist/`, `assets/`, `config/server_profile.json`, `config/vie_starter.json` và `tools/manage_access_keys.py` vào `/opt/bangbang-vie`. Khi đóng gói `server/`, loại trừ `server/admin_server.py`, `server/admin_buff_launcher.py`, `server/bangbang/network/admin_control_server.py`, `server/bangbang/network/admin_ssh.py` và `server/bangbang/application/admin_buff_launcher.py`. Giữ `client/admin/`, `tools/remote_admin.py` và các tệp khóa quản trị trên Windows. Thư mục ứng dụng cần quyền `0755` để tài khoản dịch vụ `bangbang-vie` đọc mã và tài nguyên.
- Tạo tài khoản dịch vụ game `bangbang-vie`, tài khoản chạy lệnh qua SSH `bangbang-vie-admin` với shell `nologin`, và nhóm dùng chung `bangbang-vie-data`. Đặt thư mục `data` ở quyền `2770`, thuộc `root:bangbang-vie-data`. Đặt SQLite và các tệp WAL/SHM ở quyền `0660`, cùng nhóm. Khi cập nhật, tạo bản sao nhất quán bằng API backup của SQLite.
- Khóa HMAC 32 byte tại `/etc/bangbang-vie/access.key` cần quyền `0640`, thuộc `root:bangbang-vie-data`. Sao lưu riêng khóa HMAC, vì các mã truy cập đã lưu bằng HMAC phụ thuộc vào khóa này. `run_admin.bat` thay khóa mở bảng quản trị trong `data/admin_buff.key` trên Windows mỗi lần mở bảng.
- Cài `bangbang-vie.service` từ `deployment/systemd/` vào `/etc/systemd/system/` trong container và bật bằng `systemctl enable --now bangbang-vie.service`. Cài `polkitd` và `49-bangbang-vie-admin.rules` vào `/etc/polkit-1/rules.d/`. Rule cấp cho tài khoản chạy lệnh quyền start, stop, restart unit game VIE. Kênh điều khiển nội bộ của game dùng `/run/bangbang-vie-game/control.sock`.
- Dùng proxy thiết bị Incus để nối loopback host tới loopback container trên `19200` cho game. Cài `bangbang-vie-limits.conf` trong `/etc/nginx/conf.d/`, `bangbang-vie-headers.inc` và `bangbang-vie-media.inc` ở `/etc/nginx/` và include `bangbang-vie.conf` trong gateway Nginx của host. Chạy `nginx -t` rồi reload. Tuyến HTTPS `/bangbang-vie/` dùng cổng game. `run_admin.bat` mở giao diện trên Windows và gửi từng thao tác quản trị qua SSH.
- Đặt `client/dist/offline.html` và toàn bộ `client/dist/entry/` tại `/var/www/bangbang-vie/` trên host Nginx để màn bảo trì tải được khi dịch vụ game hoặc container dừng. Khi cập nhật màn này, chép các tệp này lên host trước khi cập nhật `client/dist/index.html` trong container. Nếu thay mẫu trưng bày, chạy `python tools/build_tank_showcase.py` với Pillow để tạo sprite và danh sách ngoại hình từ catalog của game.
- Chép các bundle public `.js` và `.css` trong `client/dist/bundles/` lên `/var/www/bangbang-vie/bundles/` trước khi đổi `index.html`. Nginx phục vụ trực tiếp các tệp này khi game khởi tạo trận. Giữ các tệp theo hash của bản trước cho người chơi đang mở tab và để rollback. Kiểm tra tệp của bản mới trả mã 200 và tệp thiếu trả 404 với `Cache-Control: no-store`.
- Sau khi cập nhật, kiểm tra `/bangbang-vie/health`, đăng nhập và vào sảnh qua HTTPS. Chạy `run_admin.bat --check` trên Windows rồi kiểm tra tổng quan, bật/tắt game và dữ liệu tài khoản trong bảng quản trị.
- Kiểm thử ghép 1v1 bằng `python tools/test_rank_matchmaking.py`. Hàng chờ lấy Elo từ hồ sơ phía server. Trong các cặp chênh tối đa 50 Elo, server ghép được nhiều cặp nhất trước, ưu tiên cùng bậc rồi giảm tổng chênh Elo. Kiểm thử cần bao gồm cả tranh chỗ cuối phòng thường và hai yêu cầu tạo trận từ cùng một lượt giữ chỗ.
- Giữ thời gian sửa đổi của catalog và các tệp `.json.br`, `.json.gz` khi sao chép. Nếu cần sửa timestamp sau khi tải lên, xác minh SHA-256 của nội dung giải nén khớp catalog gốc rồi đặt timestamp của bản nén bằng timestamp của catalog. Trình duyệt hỗ trợ Brotli sẽ nhận bản `.br` khi có sẵn và mới bằng hoặc mới hơn catalog gốc.
- Khi cấp hoặc thay mã từ CLI trên VIE, chạy dưới tài khoản dịch vụ và đặt `BB_ACCESS_KEY_SECRET_FILE=/etc/bangbang-vie/access.key`. Mã mới dùng 130 bit ngẫu nhiên và có hiệu lực một năm. Mã cũ tiếp tục hoạt động, bản ghi của mã được chuyển sang HMAC khi dùng thành công. Để thay mã cho tài khoản đã có mã, chọn tùy chọn thay mã trong bảng admin hoặc dùng `issue --username <username> --replace`.

### Kênh di chuyển QUIC public

- Cài `requirements-quic.txt` vào `/opt/bangbang-vie/quic-deps` bằng Python của container. Cài `deployment/systemd/bangbang-vie-battle-quic.conf` thành `/etc/systemd/system/bangbang-vie.service.d/battle-quic.conf`, rồi chạy `systemctl daemon-reload` và khởi động lại game.
- Trên host, tạo một tunnel Playit UDP public trỏ tới `127.0.0.1:4433`. Nối loopback host với container bằng `incus config device add bangbang bbviequicrelay proxy listen=udp:127.0.0.1:4433 connect=udp:127.0.0.1:4433`. Đặt binary Playit chính thức ở `/opt/bangbang-vie-udp-relay/playitd` và khóa riêng của agent trong `/etc/bangbang-vie-udp-relay/agent.toml` với quyền `root:root` và `0600`. Cài unit `bangbang-vie-udp-relay.service` trên host rồi bật bằng `systemctl enable --now bangbang-vie-udp-relay.service`.
- Khi đổi tunnel, cập nhật địa chỉ public trong drop-in của game và `connect-src` của Nginx. Với `BB_BATTLE_QUIC_OPT_IN=1`, link game thường dùng WebSocket (TCP), còn `?udp=1` mở kênh QUIC để thử bước di chuyển liên tiếp. GATE cấp vé dùng một lần và vân tay chứng chỉ qua WebSocket đã xác thực. Bước đầu, bước dừng, mốc đồng bộ định kỳ, bắn, kỹ năng, cập nhật từ server và kết quả trận đi qua WebSocket. Đặt `BB_BATTLE_QUIC_OPT_IN=0` để trình duyệt tự đo và chọn QUIC nếu độ trễ tương đương hoặc thấp hơn WebSocket.

## Layout on Linux Target (`/opt/bangbang`)
- `client/dist/`: Vite production build (`npm run build` inside `client/`)
- `client/admin/`: Admin buff web UI
- `assets/html5/` & `assets/rez/`: Precompressed `.json.gz` catalogs and static media
- `server/`: Python modular monolith + Linux C++ `.so` binaries (`server/native/libbb_geometry.so`, `_bb_checkpoint.abi3.so`)
- `data/`: SQLite database (`bangbang.sqlite3`) and admin key (`admin_buff.key`)

## Pre-Flight Checks
1. Verify C++ native ABI & DB integrity:
   ```bash
   python3 -B -X utf8 server/app.py --help
   python3 -B -X utf8 tests/regression_suite.py --mode batch --skip-golden-hash
   ```
2. Verify Nginx `/bangbang/` reverse proxy routes HTTP + WebSocket (`/bangbang/html5/ws`), `/bangbang/api/`, `/bangbang/rez/`, and `/bangbang/capi` without altering existing Tailscale ACLs or Chess routes.

## Safe Cutover & Rollback
1. Deploy into an isolated Incus staging container or `/opt/bangbang-staging` first.
2. Back up `/opt/bangbang/data/` (`bangbang.sqlite3*` with server stopped) before switching upstream port/symlink.
3. Smoke test `/bangbang/health`, `/bangbang/html5/`, login, tank selection, match start, and reconnect on staging before switching traffic.
4. Rollback: repoint Nginx upstream / symlink back to the previous release directory and restore backed-up `data/` if needed.


## Online Access-Key Gate (1:1 Account Key)
To restrict an online deployment so only invited players can create accounts and sign in (and must enter their key on every new browser session):
1. Start the server with `--require-access-key` (or `BB_REQUIRE_ACCESS_KEY=1`) and `--trust-proxy` (or `BB_TRUST_PROXY=1`) when behind Nginx/TLS proxy:
   ```bash
   python3 -B -X utf8 /opt/bangbang/server/app.py --bind 127.0.0.1 --port 18083 --native-port 49119 --require-access-key --trust-proxy --log-level WARNING
   ```
2. Issue / list / revoke keys via CLI on the server:
   ```bash
   python3 -B -X utf8 /opt/bangbang/tools/manage_access_keys.py --database /opt/bangbang/data/bangbang.sqlite3 issue --label "Player Name"
   python3 -B -X utf8 /opt/bangbang/tools/manage_access_keys.py --database /opt/bangbang/data/bangbang.sqlite3 list
   python3 -B -X utf8 /opt/bangbang/tools/manage_access_keys.py --database /opt/bangbang/data/bangbang.sqlite3 revoke <key_id_or_username>
   ```
   Or run the standalone Admin Control server (`python3 -B -X utf8 /opt/bangbang/server/admin_server.py`) or local-only Web Admin panel on `http://127.0.0.1:18083/admin/buff/` (with `--enable-admin-buff`).
