# Viết bài, kiểm tra và sửa bài trong Catalogue Studio

## Tìm bản AI vừa viết

Trong **Sản phẩm**, xem ba cột **SEO**, **Website** và **Gen AI**. Trạng thái website phản ánh lần đồng bộ gần nhất. Khi ghi nhận được bản AI cấu trúc hợp lệ, app lưu lại trước khi chuyển sang hàng sửa. Bài chưa đạt được xem trên máy và bị chặn duyệt, gửi lên web nếu còn lỗi kiểm tra bắt buộc của bản thử.

- Nếu là bài đầu tiên, chọn dòng để đọc ngay. Nhấn **Mở rộng** để xem trọn bài, lỗi và thông số.
- Nếu đã có bài, bản mới chưa đạt được lưu riêng. Nhấp chuột phải vào sản phẩm rồi chọn **Xem bản AI cần sửa**. Bản hiện tại vẫn dùng cho luồng duyệt. Nếu đã sửa hoặc thay bản hiện tại, app bỏ qua tác vụ sửa cũ để tránh ghi đè.
- Bản cũ có trạng thái **Chờ bổ sung** có thể xem lại nếu còn file tương ứng trong pending_editor và khớp nguồn tại máy. Nếu chỉ còn nhật ký, cần viết lại.
- Lỗi API trước khi có kết quả hợp lệ sẽ không tạo bài giả. Nếu hết ngân sách 120 giây hoặc sửa không đạt, mở bản đã lưu để xem lý do. Có thể gửi góp ý AI hoặc chạy lại.

## Chọn phạm vi tự động

Mở **Sản phẩm → chọn nhóm → Viết tự động**. Phạm vi theo nhóm, độc lập với dấu tích và ô tìm kiếm. Kiểm tra danh sách STT trong hộp thoại. Có thể bỏ chọn mọi mục khác để chỉ chạy nhóm **Sửa bài chưa đạt SEO hoặc cần kiểm chứng**. Bài sai độ dài có ô riêng. Bài đã duyệt, trùng SKU hoặc đã có trạng thái trên website được loại khỏi lượt tự động.

Số lượt sửa mặc định là hai. Khi đặt về 0, không có hàng sửa sau lượt viết. Nếu lưu được dữ liệu từng đoạn của bản thử, tool có thể tiếp tục sửa theo đoạn. Bài cũ thiếu dữ liệu này có thể cần viết lại và tốn token. Phần **Viết lại → Chuẩn hóa SEO trên máy** là lựa chọn chạy cục bộ.

## Kiểm tra chất lượng

- **Công cụ → Thư viện thẻ** gộp thẻ cùng slug của các bài trong dự án. Gợi ý ưu tiên thẻ dùng trên nhiều bài và khớp nguồn. Trước khi gửi, WooCommerce đối chiếu ID thẻ theo slug.
- Liên kết liên quan chỉ xuất hiện khi có URL công khai cùng trang, khác SKU, khớp tên. Tool kiểm tra lại qua WooCommerce trước khi gửi từ ứng dụng. Khi thiếu URL hoặc không tìm được đối tượng phù hợp, không chèn liên kết.
- Gợi ý cụm từ và từ đồng nghĩa hiện trong bản xem trước. Thương hiệu và mã GTIN chỉ dùng khi có trường nguồn. App kiểm tra thông tin Product Schema cục bộ, không tự chèn thêm JSON-LD vào mô tả.
- Trong **Báo cáo → Chất lượng và chi phí AI**, nhập giá USD cho một triệu token từng model để tính phần chi phí có dữ liệu. Đây là số liệu của các bản hiện tại, không phải hóa đơn tài khoản API.

## Bản thử P8

Mở [bảng đối chiếu](previews/Doi-chieu-SEO-P8.html) trên máy, tìm theo SKU hoặc tên rồi nhấn **Xem bài**. Dữ liệu trong báo cáo phản ánh thời điểm thử trên bản sao. Không dùng file này làm bản sao lưu dự án.
