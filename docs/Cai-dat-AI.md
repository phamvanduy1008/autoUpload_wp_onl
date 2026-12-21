# Cài đặt AI và kênh đăng

Mở **Mo_tool.cmd → Cài đặt**. Chọn kênh rồi bấm **Chuyển kênh**. Lưu thay đổi trước khi chuyển sang kênh khác.

## WordPress và WooCommerce

Bấm **+ Thêm kênh** hoặc **Chỉnh sửa kênh đang dùng**. Điền tên, URL gốc HTTPS, tên đăng nhập và mật khẩu ứng dụng WordPress. Nếu chọn WooCommerce, nhập thêm Consumer Key và Consumer Secret. Bấm **Test WordPress / Woo** trước khi lưu. Hai yêu cầu GET kiểm tra tài khoản và quyền đọc danh sách, chưa kiểm tra quyền ghi. Khi lưu từ kênh .env, ứng dụng tạo hồ sơ riêng và giữ tệp .env gốc.

## AI viết bài

![Ảnh minh họa dùng cấu hình mẫu](previews/AI-settings.png)

1. Mở [Groq API Keys](https://console.groq.com/keys) hoặc [OpenRouter Keys](https://openrouter.ai/settings/keys). Tạo khóa riêng cho Catalogue Studio. Không gửi khóa qua chat.
2. Bấm tên nhà cung cấp để chọn ưu tiên. Dán khóa vào đúng dòng, chọn model và bấm **Test AI**. Mỗi lần test gửi một câu ngắn tới đúng model, có thể tính hạn mức hoặc phí theo tài khoản.
3. Chọn **Tự đổi model khi hết quota**. Chỉ bật chuyển nhà cung cấp nếu đồng ý gửi dữ liệu viết bài cho các dịch vụ khác có khóa. Kiểm tra dòng thứ tự trước khi lưu.
4. Bấm **Lưu AI cho kênh**. Các khóa nhập tại đây lưu trong Windows Credential Manager. Muốn thay khóa, dán khóa mới rồi lưu. Để trống sẽ giữ khóa cũ. Cần thu hồi khóa tại trang nhà cung cấp khi không còn sử dụng.
5. Nếu cần giới hạn miễn phí, bật **Chỉ miễn phí** rồi lưu. Chế độ này trên desktop chỉ cho phép các model miễn phí của OpenRouter với trần giá bằng 0. Ứng dụng chặn Groq và Gemini kể cả khi tài khoản đang dùng Free Tier do không thể xác định gói từ chuỗi khóa. Các chức năng nhận diện ảnh và tìm nguồn bằng Gemini cũng tạm dừng. Cấu hình này theo kênh, không áp dụng cho lệnh CLI ngoài ứng dụng.
6. Khi một model bị giới hạn, ứng dụng thử model kế tiếp trong danh sách đã bật. Khi hết hạn mức của các model, kiểm tra nhật ký rồi tiếp tục hàng đợi khi dịch vụ cấp lại hạn mức. Lỗi xác thực cần kiểm tra lại khóa.

## So sánh với bài Gemini cũ

- Trong **Sản phẩm**, tích 1–5 dòng đang hiển thị có bài Gemini đã lưu. Chọn **Công cụ → So sánh AI · thử 1–5 bài**. Kiểm tra model rồi bấm **Bắt đầu so sánh**.
- Bản thử dùng dữ liệu chữ, giữ nguyên model ưu tiên. Bài có thể cần nhiều lượt gọi để bổ sung hoặc kiểm tra. Hạn mức có thể hết trước khi đủ 5 bài. Cột bản cũ dùng dữ liệu đã lưu nên không gọi lại Gemini.
- Nhấp đúp cột tương ứng để đọc bài. Xem SEO nội bộ, số từ, token, số lượt và thời gian. Điểm này không phải kết quả Yoast thực trên website. Kiểm tra riêng thông số và tuyên bố chưa có nguồn.
- Bản thử chỉ ở trong cửa sổ, đóng sẽ mất. Không thay đổi bài gốc, trạng thái duyệt, lịch đăng hoặc WordPress. Muốn thử model khác, đổi và lưu ở Cài đặt rồi chọn cùng nhóm sản phẩm.

## Đọc hạn mức Groq và xử lý 429

- Vào **Cài đặt → AI viết bài → Hạn mức Groq**. Số dư cập nhật sau khi test hoặc viết bằng đúng khóa và model. Mở trang này không gửi thêm yêu cầu AI.
- Mỗi thẻ ghi số lượt gọi còn trong ngày, số token còn trong phút và các mốc hồi hạn mức do Groq trả về, theo giờ Việt Nam. Đây là số liệu ở lần gọi gần nhất, có thể thay đổi nếu tài khoản được sử dụng ở nơi khác. Không cộng số dư giữa các model. [Giới hạn chính thức](https://console.groq.com/docs/rate-limits) và [hạn mức tài khoản](https://console.groq.com/settings/limits).
- Chế độ **Chỉ miễn phí** khóa Groq, kể cả Test AI. Nếu muốn thử Groq, kiểm tra gói tài khoản trước, bỏ chọn **Chỉ miễn phí**, chọn Groq và nhập khóa. Bấm **Test AI** ngay trên dòng Groq. Test dùng cấu hình đang nhập, chỉ khi bấm **Lưu AI cho kênh** mới thay đổi cấu hình viết bài.
- Test AI kiểm tra riêng model đã chọn. Khi OpenRouter trả 429, đợi đến giờ thử lại nếu có. Nếu chỉ một model bị giới hạn, có thể thử model miễn phí khác. Nếu đã hết hạn mức ngày của tài khoản, đổi model có thể vẫn bị giới hạn. Dòng kết quả test không thay thế thao tác lưu khóa.
