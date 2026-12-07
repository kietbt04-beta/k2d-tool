# K2D TOOL v2.0 — Quản lý & Auto Reup TikTok

Công cụ desktop Python quản lý đa tài khoản TikTok (hỗ trợ **GPM API**, **Chromium cục bộ** và **GoLogin (Orbita / Cloud)**), quét chỉ số & check thông tin siêu tốc bằng thuần HTTP Request, đăng video hàng loạt và Auto YouTube → TikTok.

## Cài đặt
1. Cài Python 3.10 trở lên và GPMLogin Global (hoặc GPM Login bản VN).
2. Chạy `setup.bat` để cài `requests`, `playwright` và `yt-dlp`. Muốn kiểm tra file video trước khi đăng thì cài thêm ffmpeg (có `ffprobe` trong PATH). Không cần `playwright install` vì tool dùng trình duyệt của GPM.
3. Chạy `run.bat` (hoặc `python main.py`).

## Cách dùng
1. **⚙ Cài đặt**: chọn loại GPM và Local API URL (GPMLogin Global mặc định `http://127.0.0.1:9495`, GPM VN mặc định `http://127.0.0.1:19995`). Bấm *Test kết nối GPM*.
2. **⟳ Đồng bộ GPM**: kéo toàn bộ profile của GPM vào bảng tài khoản.
3. Đăng nhập TikTok trong từng profile, có 2 cách: chuột phải → *Mở profile GPM* rồi tự đăng nhập, hoặc dùng cookie có sẵn trong GPM.
4. **✓ Check login**: tool mở profile, vào TikTok Studio, ghi lại Logged = Yes/No và username.
   **📊 Quét chỉ số**: đọc follow, like và số video công khai của tài khoản (cần đã Check login để có username).
5. Chuột phải → *Đặt thư mục upload riêng*: video trong thư mục đó được đưa vào hàng đợi của tài khoản.
6. Nếu cần, chọn video ở bảng dưới → *Sửa caption/hẹn giờ* hoặc *Lên lịch tự động* (chia video vào N khung giờ mỗi ngày).
7. **▶ Bắt đầu đăng**: chạy song song theo *Số luồng*. Mỗi luồng mở 1 profile, đăng tối đa *N video/tài khoản*, rồi đóng profile.

Trước khi đăng, tool kiểm tra file video bằng ffprobe (hỏng, quá ngắn, quá dài thì bỏ qua và ghi lỗi). Bật **Chạy lặp tự động** trong Cài đặt để tool tự đăng tiếp sau mỗi N phút cho đến khi bấm Dừng. Mọi log được ghi vào `data/tool.log`.

Chế độ đăng: `post` (đăng ngay, hoặc hẹn giờ nếu video có lịch), `draft` (lưu nháp), `dry_run` (làm hết các bước nhưng không bấm Đăng, nên chạy thử chế độ này trước).

## Cấu trúc
| File | Vai trò |
|---|---|
| `app/gpm_client.py` | Client Local API của GPM: list/start/stop profile, lấy cổng CDP. Hỗ trợ v1 (Global) và v3 (VN) |
| `app/gologin_provider.py` | Provider GoLogin (Official REST API + Local API :36912 / Cloud Browser), lưu token bảo mật bằng Windows DPAPI và khóa phiên đa luồng |
| `app/tiktok_api.py` | Quét chỉ số kênh, Check Login, VVP, BKT, KYC, Doanh thu/Số dư, PayPal, Quốc gia thuần HTTP Request |
| `app/tiktok_uploader.py` | Playwright `connect_over_cdp` vào profile GPM: upload file, caption, hashtag, hẹn giờ, đăng, xác nhận kết quả |
| `app/worker.py` | Chạy đa luồng, xếp vị trí cửa sổ, ghi trạng thái, gửi thông báo Telegram |
| `app/db.py` | SQLite (`data/tool.db`): tài khoản, hàng đợi video, trạng thái |
| `app/gui.py` | Giao diện tkinter (bảng tài khoản, bảng video, log, menu chuột phải, cài đặt) |

Khi đăng lỗi, ảnh chụp màn hình được lưu ở `data/screenshots/`.

## Lấy gì từ 3 nguồn tham khảo
- **GPMLoginGlobalApiDocs**: endpoint `/api/v1/profiles`, `/profiles/start/{id}` (trả về `remote_debugging_port`), `/profiles/stop/{id}`, cùng các tham số `window_scale`, `window_pos` và `window_size` để xếp cửa sổ khi chạy nhiều luồng.
- **luno-automation `bulk_upload.py` / `tiktok_uploader.py`**:
  - Các selector `data-e2e` ổn định: `caption_container`, `post_video_button`, `save_draft_button`, `schedule_container`.
  - Cách gắn hashtag bằng Enter trên dropdown gợi ý.
  - Bộ chọn giờ (bước 5 phút) và chọn lịch.
  - Phát hiện popup "Nội dung có thể sẽ bị hạn chế".
  - Chế độ `dry_run`/`draft`, nghỉ giữa các video, lên lịch N khung giờ mỗi ngày.
- **AutoSocial `tiktok-uploader.js`**:
  - Xác nhận đăng thật (thông báo thành công / trang rời khỏi /upload).
  - Đóng các overlay chặn nút Đăng.
  - Chụp màn hình khi lỗi.
  - Không dùng persistent context riêng: ở đây thay bằng profile GPM.

## Lưu ý
- Selector của TikTok Studio thay đổi theo thời gian. Nếu một bước lỗi, xem ảnh trong `data/screenshots/` rồi sửa selector trong `app/tiktok_uploader.py`.
- TikTok chỉ cho hẹn giờ tối đa khoảng 10 ngày, theo bước 5 phút.
- Tự động hoá đăng bài có thể vi phạm Điều khoản của TikTok. Hãy giữ tần suất hợp lý và chỉ đăng nội dung bạn có quyền.

## Tính năng chính K2D TOOL v2.0
- **Đa trình duyệt điều khiển**: hỗ trợ **GPM API** (Global v1 / VN v3), **Chromium cục bộ** và **GoLogin** (Local Orbita `:36912` hoặc Cloud Browser, token mã hóa Windows DPAPI).
- **Quét & Check siêu tốc 100% HTTP Request (không mở trình duyệt)**: Thống kê video kênh, Quét chỉ số kênh (`Views 30d`, `Follow`, `Tổng View`, `Video`, `Tym`), Check Login, Quét VVP, Check BKT, Check KYC/VAT, Check Quốc gia (QG), Quét Doanh Thu / Số Dư (`$Earned` / `$Balance`), Check PayPal liên kết và Cập nhật ID kênh.
- **Menu trên cùng**: `API | Cookie` (cấu hình GPM/Orbita, import cookie, đồng bộ GPM), `Thùng rác` (khôi phục / xóa vĩnh viễn sạch Profile đồng bộ GPM/Chromium), `Hướng dẫn sử dụng`, `Dọn dẹp trình duyệt` (đóng Chromium + dọn cache + xóa ảnh lỗi cũ).
- **Tab Quản lý TikTok Video**:
  - Thanh công cụ: Dự án (`+ Tạo dự án`, `Lưu dự án`, `Xóa dự án`), trạng thái `Activity API / Upload`, chọn trình duyệt **GPM API / Chromium / Orbita (GoLogin)** + nút `Chuyển trình duyệt`, `Luồng check`, tìm kiếm nhanh, `+ Add 1 profile` (form 2 cột đầy đủ 2FA Get code, kiểm tra hòm thư Hotmail/DongVan/Mail.tm, mail khôi phục, RefreshToken/ClientID, Cookie), `Add nhiều` (trình nhập hàng loạt tùy biến quy tắc `|` & nạp TXT), `Show all`.
  - **Bảng tài khoản 28 cột**: `STT, Avt, Tên hồ sơ, Logged, Proxy, Type, ID Tiktok, Views(30d), T.Follows, T.Views, Tổng Like, T.Video, Email, Thư mục upload, Tình trạng, Cookie, $Earned, $Balance, CS, RPM, QG, KYC, Note, Re.Apply, Privacy, VAT, VVP, Paypal`.
  - **Menu chuột phải 28 mục + Sắp xếp + Copy thông tin**: Thống kê video kênh, Quét chỉ số kênh, Quét tình trạng Logged (Cookie API nhanh + fallback trình duyệt), Quét video vi phạm (VVP), Xóa video trên kênh, Sửa thông tin tài khoản, Đăng nhập tự động (Cookie / Email+Pass / 2FA / Hotmail OTP), Đăng nhập Hotmail tự động lưu session, Mở Chrome Profile, Gửi đơn đăng ký BKT, Check tình trạng BKT (API), Check KYC/VAT, Check quốc gia (QG), Kháng cáo Kênh/Video (Auto Appeal 4 mẫu chuẩn), Rút khỏi Quỹ Kiếm Tiền (Opt-out), Quét Doanh Thu & Số Dư ($Earned/$Balance/RPM), Cài đặt Min Pay, Cài đặt Proxy hàng loạt đồng bộ GPM, Chuyển dự án, Thêm liên kết PayPal (link bypass OTP), Check PayPal liên kết (API), Copy thông tin, Xuất TXT (Live Preview & chip chèn nhanh), Đặt thư mục upload riêng, Load Video Folder riêng, Cập nhật lại ID kênh đồng bộ GPM, Mở Thùng Rác Video TikTok (30 ngày), Xóa tài khoản vào Thùng rác.
  - **Cửa sổ Dữ liệu hồ sơ (3 tab)**: *Công cụ*, *Dạng bảng compact* (4 thẻ Views 30d / Tổng Views / Followers / Likes + cột Run tick chọn + cột Xem mở web), *Kiểm tra vi phạm (Chỉ video lỗi)* (4 thẻ Tổng lỗi / Không nguyên tác / Chất lượng thấp / Đã kháng cáo + Tự động kháng cáo + Đổi riêng tư + Xóa video lỗi + Check shadowban + Thùng rác 30d).
  - **Bảng video & Màn hình theo dõi**: Nút gradient `Bắt đầu Upload`, `Dừng`, `Xóa bảng`, `Màn hình theo dõi`, `Thư mục`, `Lên lịch`, `Xóa lịch`. Chuột phải 11 mục gồm đổi tiêu đề đơn/hàng loạt, `Chọn kênh upload` (4 kiểu rải: đơn lẻ / đan xen / ngẫu nhiên / Tất cả), `Load các video vào hàng chờ`. Cửa sổ `Màn hình theo dõi` có danh sách hàng chờ nhóm theo kênh (2 pill trạng thái từng bước upload, chạy/dừng riêng từng kênh) + lưới nhúng cửa sổ trình duyệt split-screen + tự xóa video sau khi đăng + Auto dọn cache.
- **Tab Auto YouTube -> TikTok**:
  - Hỗ trợ **YouTube Data API v3 đa key** (tự động xoay key & khóa 24h khi hết quota), fallback `yt-dlp`, hỗ trợ File Cookie YT, Thư mục Output, tùy chọn chất lượng (`480p / 720p (Vừa) / 1080p (Nét) / Tốt nhất`).
  - 5 chế độ: `Up siêu tốc (Giữ Profile)`, `Chạy Ẩn Upload`, `Render GPU VGA` (tự phát hiện NVENC / AMF / QSV, fallback CPU), `Render Shorts > 60s` (tự lặp hoặc làm chậm mượt vượt 61.5s đạt chuẩn Creator Rewards), `Xóa video sau khi Up`.
  - **Telegram Bot Realtime**: thông báo chi tiết từng video hoàn thành kèm thời gian Tải / Render / GPM Upload / Tổng cộng.
