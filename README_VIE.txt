BANG BANG VIE — BAN ONLINE

CHƠI GAME
https://august.tail451544.ts.net/bangbang-vie/html5/
Dùng mã truy cập được cấp. Chỉ điền tên tài khoản ở lần tạo đầu tiên.
Tài khoản đã tạo chỉ cần nhập mã và để trống ô tên. Mã game của admin nằm trong access.key trên Windows.
Sau khi kích hoạt đợt nâng cấp tài khoản, dùng mục “Tài khoản và mật khẩu”
để đăng ký, xác minh email, liên kết tài khoản cũ và khôi phục mật khẩu.
Tài khoản đã đặt mật khẩu cần nhập mật khẩu cùng mã truy cập khi vào game online.

QUẢN TRỊ TỪ WINDOWS
1. Chạy run_admin.bat. Bảng quản trị chạy trên Windows tại http://127.0.0.1:19211/admin/buff/.
2. Mở data\admin_buff.key trong thư mục project để lấy khóa. Mỗi lần mở bảng bằng run_admin.bat sẽ sinh khóa mới và kết thúc các phiên dùng khóa cũ. Giữ cửa sổ run_admin.bat mở khi thao tác.
3. Dùng bảng quản trị để bật/tắt game, chuyển chế độ bảo trì, cấp mã truy cập, quản lý tài khoản và xem thống kê.
4. Dùng run_admin.bat --check để kiểm tra quyền truy cập dữ liệu qua SSH tới ubuntu@100.91.2.29.
5. Dùng run_admin.bat --stop để đóng bảng quản trị trên Windows.

DỮ LIỆU MÁY CHỦ
Game chạy trong container Incus bangbang. Cơ sở dữ liệu game nằm tại
/opt/bangbang-vie/data/bangbang.sqlite3. Bảng quản trị trên Windows gửi từng thao tác tới container
qua SSH. Chỉ game có dịch vụ HTTP trên máy chủ. Khóa mở bảng quản trị được giữ trên Windows.

CHẠY THỬ CỤC BỘ
run_online.bat mở game ở http://127.0.0.1:19200/html5/.
run_admin.bat --local mở bảng quản trị dùng dữ liệu cục bộ ở http://127.0.0.1:19210/admin/buff/ và cũng sinh khóa mới trong data\admin_buff.key.
stop.bat dừng hai tiến trình cục bộ. Để dừng game trong container, dùng bảng quản trị qua SSH.
