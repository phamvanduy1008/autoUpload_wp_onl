# Đồng bộ Catalogue Studio giữa hai máy

Dùng một dự án Supabase riêng cho nhóm máy tin cậy. Cả hai máy cần bản ứng dụng có tab **Cài đặt → Đồng bộ**. Không cần tạo người dùng cho từng máy.

## Tạo kết nối

Nếu đã cài bản SQL trước, chạy lại toàn bộ setup.sql để cập nhật kiểm tra SKU và quyền viết tạm thời. Giữ mã đồng bộ cũ. Lưu ý dùng mã đồng bộ 64 ký tự chứ không dùng secret key của Supabase.

1. Đăng nhập [Supabase Dashboard](https://supabase.com/dashboard), tạo **New project** với gói Free. Lưu mật khẩu cơ sở dữ liệu ở nơi an toàn. Ứng dụng không dùng mật khẩu này.
2. Mở **SQL Editor → New query**. Dán toàn bộ [setup.sql](setup.sql), bấm **Run**. Cất giá trị `sync_code` trả về trong trình quản lý mật khẩu. Chạy lại sẽ giữ mã cũ và không hiện lại mã.
3. Trong **Connect** lấy **Project URL** dạng `https://xxxxx.supabase.co`. Trong **Settings → API Keys** lấy [Publishable key](https://supabase.com/docs/guides/api/api-keys) bắt đầu bằng `sb_publishable_`. Giữ Data API hoạt động với schema public. Không mở schema studio_private qua API.
4. Trong Supabase **Edge Functions → Deploy a new function → Via Editor**, tạo `catalogue-assets` và dán [index.ts](functions/catalogue-assets/index.ts). Tắt **Verify JWT** riêng cho hàm này. Hàm tự xác thực mã đồng bộ, chỉ đọc và thêm ảnh theo SHA-256. Có thể dùng CLI `supabase functions deploy catalogue-assets --no-verify-jwt` từ dự án đã liên kết. Giữ bucket `catalogue-assets` riêng tư. Kiểm tra không có policy Storage rộng cho phép client đọc hoặc ghi trực tiếp. Cần có biến mặc định SUPABASE_SERVICE_ROLE_KEY ở máy chủ. Không đưa biến này vào app.
5. Máy A chọn kênh WordPress và dự án gốc. Vào **Tổng quan → Cloud Project**. Nhập URL, Publishable key, sync_code, mã dự án tự đặt. Bấm **Gửi dự án lên cloud**. Chờ danh mục và bài viết đồng bộ xong trước khi nhận trên máy B. Kiểm tra kết nối chỉ thử RPC.
6. Máy B chọn cùng website, nhập ba thông tin kết nối rồi **Tìm dự án → chọn dự án → Mở từ cloud**. Đặt tên thư mục mới. Studio mặc định chỉ tải ảnh khi xem sản phẩm. Muốn dùng ngoại tuyến hãy chọn **Tải đủ ảnh để dùng ngoại tuyến** trước. Kiểm tra số dòng, ảnh, bài, trạng thái duyệt và nhật ký. Máy cũ đã có cùng nguồn có thể tiếp tục dùng đồng bộ bài riêng.
7. Kiểm tra một SKU trên cả hai máy. Bật đồng bộ tự động và lưu trên từng máy nếu muốn. Hai bản Studio mới dùng Supabase Broadcast để báo có thay đổi. Chỉ gửi tín hiệu trống. Máy nhận kiểm tra lại phiên bản qua RPC khi rảnh và đối chiếu mỗi 30 giây nếu bỏ lỡ tín hiệu. Khi mất mạng vẫn có thể lưu bài tại máy.

Khi bật tự đồng bộ, mỗi lượt viết AI phải giữ chỗ SKU trên máy chủ trước khi gọi AI. Mỗi chỗ hết hạn sau 4 phút nếu ứng dụng bị tắt đột ngột. Bài được gửi khi lưu xong và đồng bộ lại sau hàng đợi. Nếu không có mạng, tắt tự đồng bộ và lưu cấu hình để viết riêng. Trong chế độ này không có cơ chế ngăn hai máy viết trùng. Cột Cloud gần nhất hiển thị kết quả lần đối chiếu gần nhất, không phải thông tin trực tiếp.

## Giới hạn theo website

Chạy toàn bộ setup.sql trước. Quản trị viên sửa website trong [issue_site_key.sql](issue_site_key.sql) và chạy riêng cho từng máy. Dùng mã mới ở Cài đặt → Đồng bộ. Mã theo website cho phép mở, tải ảnh và đồng bộ bài của các dự án đã có trên website đó. Chỉ máy quản trị gửi danh mục và ảnh mới. Mã quản trị và mã Client cũ vẫn giữ quyền cũ. Khi thu hồi mã, dữ liệu đã tải trên máy vẫn còn.

## Phạm vi và xử lý khác biệt

- Nội dung bài đã lưu, SEO, trạng thái duyệt và thông tin WordPress đã ghi nhận đi kèm từng bài. Đồng bộ không gọi WordPress. Trạng thái website là bản ghi lần kiểm tra gần nhất.
- PDF, ảnh toàn dòng, ảnh chưa lưu thành sản phẩm, giá tùy chỉnh, bản sửa đang chờ, lịch sử, hàng đợi, khóa AI và thông tin đăng nhập WordPress không đi qua dịch vụ này. Gửi dự án chuyển trường sản phẩm chuẩn, giá lẻ đề xuất và ảnh đại diện. Không chuyển cột tùy biến hoặc quy trình nghiên cứu ảnh. Bản nhận là danh mục sản phẩm, không có PDF nguồn để cắt lại. Gửi lại danh mục từ máy gốc khi thêm sản phẩm. Máy nhận tự ghép dòng mới nếu các dòng cũ còn nguyên. Khi có sửa hoặc xóa dòng, mở bản cloud vào thư mục riêng để đối chiếu. Xóa bài trên một máy không xóa bản trên cloud.
- Nếu hai bản cùng thay đổi, vào **Đồng bộ → Xử lý khác biệt**. Xem chi tiết rồi chọn bản muốn giữ. Hai bản được lưu ở `automation_data/cloud/conflicts` trên máy giải quyết. Nếu gặp SKU trùng, tên khác hoặc sản phẩm thiếu, kiểm tra lại dự án và dữ liệu nguồn.
- Mã đồng bộ cho phép đọc và sửa mọi dự án trên cùng Supabase khi có thông tin kết nối. Chỉ chia sẻ qua kênh riêng cho máy tin cậy. Không nhập service_role hoặc secret key. Dùng Supabase riêng cho khách hàng độc lập.
- Nếu mất hoặc lộ mã, chạy riêng đoạn sau trong SQL Editor rồi thay mã trên tất cả máy. Dữ liệu bài vẫn được giữ.

```sql
with secret as materialized (
  select replace(gen_random_uuid()::text || gen_random_uuid()::text,'-','') as token
)
update studio_private.projects set key_hash=sha256(convert_to(secret.token,'UTF8'))
from secret where id='' returning secret.token as sync_code;
```

Giữ bản sao ZIP định kỳ và theo dõi [giới hạn Free](https://supabase.com/pricing). Đồng bộ không thay thế sao lưu.

## Hạn mức và bảo toàn dữ liệu

Mỗi ảnh tối đa 6 MiB. Mỗi danh mục tối đa 10.000 sản phẩm và 12 MiB JSON. Ảnh dùng chung theo nội dung, danh mục chỉ ghi sau khi các ảnh có mặt. Khi lỗi hãy thử lại cùng mã. Ảnh đã gửi không tự xóa trên Storage kể cả khi dừng giữa chừng. Không xóa ảnh bằng tay nếu chưa kiểm tra mọi dự án tham chiếu. Máy nhận lưu bản đệm ở automation_data/cloud/cache, dọn theo cài đặt. Không tự xóa ảnh dự án.

Nếu mã đồng bộ từng bị lộ, thay bằng cách chạy câu lệnh dưới đây trong SQL Editor rồi cập nhật mã trên các máy tin cậy. Khóa Supabase đã lộ cần thu hồi riêng trong Dashboard.

```sql
with s as materialized (select replace(gen_random_uuid()::text || gen_random_uuid()::text,'-','') as code)
update studio_private.projects set key_hash=sha256(convert_to(s.code,'UTF8')) from s
where id='' returning s.code as sync_code;
```
