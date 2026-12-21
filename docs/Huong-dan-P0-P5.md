# Catalogue Studio · Hướng dẫn sử dụng sau nâng cấp

## Kiểm tra dữ liệu trước khi gửi

Mở **Cài đặt → Kiểm tra dự án** để rà ảnh và đối chiếu bài đã lưu với nguồn. Kết quả này không xác minh tính đúng đắn của từng câu. Khi chuyển máy hãy dùng **Xuất dự án ZIP**. Bản sao lưu SQLite riêng không chứa toàn bộ ảnh và bài.

Trong **Sản phẩm**, dùng Ctrl+F để tìm không dấu, Ctrl+Enter để mở bài và F5 để tải lại. Chuột phải lên một dòng để sao chép SKU, mở bài hoặc quản trị. Số từ nằm dưới điểm SEO. Bộ lọc được nhớ theo dự án. Khi thu hẹp kết quả, chọn **Chỉ giữ dòng hiện** để bỏ các dấu tích ngoài màn hình. Nếu xóa từ khóa trước khi làm bước này, các lựa chọn cũ có thể xuất hiện lại.

## Duyệt và chỉnh bài

Trong **Duyệt bài**, đối chiếu câu tô vàng với dữ liệu bên trái. Đây là cảnh báo theo quy tắc, có thể nhận nhầm hoặc bỏ sót. Sửa trực tiếp hoặc gửi góp ý cho AI. Fast V7 đã có bước sửa từng trường và đoạn trong quá trình tạo bài. Góp ý viết lại có thể chạy lại toàn bài. Nút **Phiên bản** ở trang Sản phẩm cho phép quay lại bản trước còn tương thích với nguồn. Kiểm tra lại trạng thái duyệt sau khi đổi bản.

Trong **Báo cáo → Hiệu quả Gemini**, nhập đơn giá USD trên một triệu token đầu vào và đầu ra theo từng model. Bảng tổng hợp theo nhóm hàng. Điểm SEO là đánh giá nội bộ. Thời gian tính theo các lượt gọi được lưu trong bài. Tỷ lệ thành công và chi phí chỉ tính dữ liệu ghi nhận trong các phiên bản hiện tại, không bao gồm toàn bộ yêu cầu bị lỗi hoặc ưu đãi nhà cung cấp. Dấu gạch ngang biểu thị thiếu đơn giá hoặc dữ liệu sử dụng.

## Đăng và lịch

1. Chọn sản phẩm cần xử lý. Dùng **Thao tác khác → Đồng bộ bài đã chọn** nếu trạng thái đã cũ.
2. Chọn **Đăng ngay → Kiểm tra để đăng** hoặc **Hẹn giờ → Xem trước lịch**. Đối chiếu sử dụng yêu cầu đọc web. Hủy ở bảng đối chiếu sẽ không gửi lệnh công khai.
3. So sánh giá máy, giá thường trên web và giá đang bán. Nếu chênh giá thường, kiểm tra và cập nhật bản nháp hoặc sửa giá máy trước khi thử lại. Giá khuyến mãi có thể khác giá thường. Dòng lỗi bị bỏ qua. Xem kỹ tổng số bài và tên miền trước khi xác nhận.
4. Bài đã có ID sử dụng nội dung web. Đăng ngay một bài đang hẹn sẽ thay lịch cũ. Lệnh được gửi tuần tự, giờ thực tế có thể lệch nhau. Kiểm tra **Link bài đăng** và **Báo cáo** khi xong.
5. Mở **Thao tác khác → Lịch tuần và tháng**. Chọn ngày trên lịch để đổi tuần, kéo một bài sang ngày khác trong tuần rồi xem trước. Có thể sửa cả ngày và giờ trong bảng. Các thay đổi chỉ gửi sau xác nhận.
6. Bộ lọc **Quá giờ** liệt kê các lịch đã đến hạn nhưng máy chưa nhận trạng thái mới. Dùng **Kiểm tra tất cả lịch đã hẹn**. Có thể bật tự đồng bộ lịch khi mở app cho kênh hiện tại. Tùy chọn này mặc định tắt, chỉ đọc lịch của dự án đang mở. WordPress chịu trách nhiệm thực thi lịch trên máy chủ.

Đối chiếu khi gửi giúp phát hiện thay đổi giữa hai lần đọc. Việc bảo đảm tuyệt đối khi nhiều người cùng sửa cần cơ chế kiểm tra phiên bản ngay trên máy chủ. Nếu mạng gián đoạn, đồng bộ trước khi thử lại.

## Sao lưu và tiếp tục

Vào **Cài đặt → Mở sao lưu** để xem các gói trước khi nhập dự án, cập nhật giá hàng loạt, ghép ảnh, duyệt hoặc viết hàng loạt. Gói chứa dữ liệu nội bộ, không gửi thay ZIP bàn giao. Giữ bản dự phòng riêng ở ổ khác. App không tự xóa bản lưu cũ. Khi còn việc AI sau gián đoạn, dùng **Tổng quan → Tiếp tục hàng đợi**, xem số bài và xác nhận. Việc đăng web không tự khởi động lại.

## Phạm vi đã thử

- 120 kiểm thử ngoại tuyến. Các ca WordPress dùng máy chủ giả lập. Chưa thử với hosting, API Gemini thật hoặc máy Windows sạch trong đợt này.
- ZIP nhập vào môi trường tạm có 926 sản phẩm, 926 ảnh, 38 bài đủ khoảng từ và 4 bài đã duyệt. Không nhập đè dữ liệu đang dùng.
- Một lần đo Qt 1280 × 700 với dữ liệu đọc sẵn, cấu hình và Registry giả lập. Dựng bảng 599 ms, làm mới bảng không đổi 36 ms. Cả hai truy vấn hop và hộp đều tìm thấy 118 dòng.
