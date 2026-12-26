# Bang Bang VIE: hướng dẫn cho trợ lý AI

Trả lời người dùng bằng tiếng Việt.

## Khi người dùng bảo "deploy" (hoặc "đẩy lên server", "đưa lên", "cập nhật server")

Một lệnh lo cả asset (CDN R2 và server) lẫn code game. Không tự ghép các bước bằng tay.

1. `python -B -X utf8 tools/deploy.py --check` để xem sẽ đưa gì lên. Lệnh này không ghi gì.
2. Đọc danh sách file. Có file lạ không thuộc việc đang làm thì hỏi người dùng trước.
3. `python -B -X utf8 tools/deploy.py --yes -m "Tóm tắt thay đổi bằng tiếng Việt"`
4. Chỉ báo xong khi thấy dòng `DEPLOY XONG`. Thấy `DỪNG:` thì báo đúng lý do đó.

Game sẽ khởi động lại, ai đang trong trận sẽ bị ngắt. Mỗi lần chạy mất vài phút, nên chạy ngầm.

| Lệnh dừng vì | Cách xử lý |
|---|---|
| Chưa có khoá R2 | Người dùng tự chạy `deploy.bat --setup-cdn` một lần. Không hỏi xin khoá trong chat. |
| Server có file khác bản đã deploy | Chép phần sửa đó vào project trước. `--overwrite-server` chỉ khi người dùng đồng ý bỏ. |
| Test hỏng | Sửa lỗi. Không dùng `--skip-tests` nếu người dùng không yêu cầu. |
| GitHub có bản mới hơn | `git pull` rồi deploy lại. |

**Quay về bản cũ:** `git revert <commit>` rồi deploy như thường. Server giữ 10 bản backup code và
database gần nhất ở `/opt/bangbang-vie/.deploy/backups`.

## Quy tắc chung

- Chỉ commit, push, deploy khi người dùng yêu cầu.
- Không ghi đè `config/server_profile.json` trên server.
- Không đưa `data/`, `access.key`, mật khẩu hay khoá lên GitHub.
- Sửa asset, buff, chiêu hay mô tả: làm theo `docs/ASSET_CHANGELOG.md` và ghi thêm một dòng nhật ký.
- Sửa ảnh trong `assets/` thì đặt tên file mới. Trình duyệt giữ bản cũ của file trùng tên tới một năm.
