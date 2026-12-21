# Kiểm thử Catalogue Studio trên Windows

Python 3.11.9, Qt offscreen 1280 × 700. Kiểm tra mã trong thư mục làm việc, gồm thay đổi chưa commit. 107/107 test unittest đạt trong 28,1 giây. Các tình huống dưới đây được chạy bổ sung ngoài 107 test. Không dùng API thật. Không thay đổi catalogue, cấu hình hoặc dữ liệu WordPress.

## Ưu tiên sửa trước khi đăng hàng loạt

| Mức | Cách tái hiện với httpx.MockTransport | Kết quả | Tiêu chí nghiệm thu |
|---|---|---|---|
| P1 | Shop.schedule nhận draft #77, SKU 003, đủ chữ, images rỗng và regular_price rỗng | Vẫn POST và báo đã hẹn | Khi thiếu ảnh hoặc thiếu giá hợp lệ, chặn cả hẹn giờ lẫn đăng ngay. Hiển thị SKU và lý do. Kiểm thử từng lỗi riêng và kết hợp |
| P1 | Bản nháp đã có trên web, bảng hiện 45.000 đ, giá web 99.000 đ, đủ ảnh và chữ. Gọi publish_now như Jobs.process | Máy chủ giả lập công khai giá 99.000 đ. Hộp thoại nói dùng nội dung web nhưng thiếu so sánh giá | Đọc trước và so sánh giá, hiển thị cả hai giá, xử lý giá khuyến mãi riêng. Nếu giá vừa thay đổi thì dừng dòng đó để người dùng quyết định. Không tự sửa giá |
| P1 | Đổi lịch từ T sang T+1h. Giả lập quản trị viên đổi lịch thành T+3h giữa lần GET WooCommerce và GET WordPress | Lệnh POST ghi đè lịch T+3h thành T+1h | Đối chiếu lại date_gmt ở lần đọc cuối. Nếu khác thì không POST, tải lại lịch. Kiểm tra cả hủy lịch và đăng sớm. Muốn loại bỏ hoàn toàn xung đột giữa GET và POST cần kiểm tra phiên bản ngay phía máy chủ |
| P2 | Đồng bộ nháp #77 thành công, sau đó tìm theo SKU trả về danh sách rỗng | Báo lỗi nhưng Registry.remote vẫn giữ nháp #77 | Giữ lịch sử và gắn cờ chưa xác minh, chặn thao tác ghi đến khi đồng bộ thành công. Không tự tạo lại |
| P2 | Dòng có needs_identity=True, đủ giá, duyệt và hợp lệ | blocker trả về chuỗi rỗng, lọc Có thể hẹn vẫn nhận. Manager.launch chặn ở cuối | Dùng cùng quy tắc cho bộ lọc, bảng xem trước và lúc gửi. Không để người dùng chọn giờ xong mới biết bị chặn |

Các điểm kiểm tra trong mã gồm auto_upload/catalogue_jobs.py (Shop.sync, schedule, publish_now), auto_upload/ui/desktop_worker.py (Jobs.process), auto_upload/ui/schedule_dialog.py (blocker, immediate_blocker), auto_upload/ui/catalogue_app.py (apply_filter, action, launch).

## Dữ liệu và giao diện

- Đọc catalogue gốc được 926 dòng và đủ ảnh. 113 dòng chưa có giá bán lẻ trong JSON gốc, chưa tính giá nhập riêng theo kênh. SKU 4580297235737 xuất hiện ở STT 303 và 410. Giữ cả hai dòng và đối chiếu giá, nhóm trước khi chọn bản đại diện.
- Giải nén và nhập KONBINI-ban-giao.zip bằng import_zip trong thư mục tạm với SQLite mới mất 10,93 giây. Đọc lại được 926 dòng, 926 đường dẫn ảnh tồn tại, 38 bài đạt khoảng 1.000–1.200 theo bộ đếm nội bộ, 4 duyệt khớp hash. Gói không kèm lịch sử liên kết web. Chưa kiểm tra thủ công nội dung từng bài hay từng ảnh.
- Chọn 926 dòng rồi lọc Nakaya còn 22 dòng được thao tác. Xóa bộ lọc khôi phục 926 lựa chọn. Nên cảnh báo khi số lượng tăng mạnh và cho phép chỉ giữ các dòng đang hiện.
- Tìm hop trả 0, hộp trả 118. Nên tạo khóa tìm kiếm không dấu, chuyển đ thành d, giữ nguyên SKU gốc. Đối chiếu thêm HỘP, hop và chuỗi Unicode tách dấu.
- main_words trong auto_upload/content/seo_checks.py chỉ tính sau tiêu đề H3 thứ hai. Mẫu 1.050 từ chuyển hai H3 sang H2 thì trả về 0. Đây là rủi ro khi sửa HTML ngoài app. Tách thân bài bằng cấu trúc rõ ràng, kiểm tra H2/H3 và loại trừ thông số, chú thích, chân trang.
- Một lần đo Qt với Registry và cài đặt giả lập, 926 sản phẩm thật đã đọc vào bộ nhớ. Dựng lại bảng 550 ms, chọn hết 14 ms, lọc Nakaya 24 ms, chuyển sang đăng khi chọn hết 146 ms. Riêng panel Đăng ngay mất 29 ms cho 926 dòng và 59 ms cho 2.000 dòng mô phỏng. Chưa phải phép đo khởi động EXE hoặc toàn bộ app 2.000 sản phẩm. Ưu tiên tránh dựng lại toàn bảng sau mỗi tác vụ trước khi thay kiến trúc.

## Đối chiếu tài liệu và thử tiếp

- [WooCommerce Products](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/) mô tả price, regular_price, sale_price và images. Đối chiếu giá thực tế trước khi xác nhận.
- [WordPress REST](https://developer.wordpress.org/rest-api/reference/posts/) mô tả modified_gmt. Cần xác minh trường tương ứng trên route product của website trước khi dùng.
- [WP-Cron](https://developer.wordpress.org/plugins/cron/) phụ thuộc lượt tải trang theo cơ chế mặc định. Phân biệt đã nhận lịch với đã xuất bản, kiểm tra bài quá giờ khi mở lại app. Chưa xác minh cron của hosting.
- [Qt QSortFilterProxyModel](https://doc.qt.io/qt-6/qsortfilterproxymodel.html) hỗ trợ bộ lọc tùy chỉnh nếu danh sách tăng lớn. Hiện có thể chuẩn hóa khóa tìm kiếm một lần trước.
- Trước khi giao khách, chạy trên máy Windows sạch và web staging riêng. Thử đóng ứng dụng giữa lô, đổi kênh, mất mạng sau khi gửi, đổi giá khi đang chờ, kiểm tra bài sau giờ hẹn và kiểm tra Yoast trong trang quản trị.
