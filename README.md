# Web thu thập dữ liệu giọng nói — Deploy GitHub Pages + Render + Cloudflare R2

Kiến trúc:

```
[ Trình duyệt người dùng ]
         │
         │  GET trang web (HTML/CSS/JS)
         ▼
[ GitHub Pages: username.github.io ]   ← frontend tĩnh
         │
         │  fetch() gọi API (CORS)
         ▼
[ Render: stt-collector-backend.onrender.com ]   ← Flask backend (free)
         │
         │  upload file .wav qua S3 API
         ▼
[ Cloudflare R2: bucket stt-dataset ]   ← lưu file vĩnh viễn (free 10GB)
```

**Vì sao không lưu file thẳng trên Render?** Render free tier có ổ đĩa
tạm thời (ephemeral) — mọi file ghi lên sẽ **mất sạch** mỗi khi service
ngủ rồi thức dậy hoặc redeploy. R2 lưu vĩnh viễn, free 10GB, không
tính phí băng thông tải xuống.

---

## BƯỚC 1 — Tạo Cloudflare R2 bucket

1. Vào https://dash.cloudflare.com → đăng ký tài khoản free nếu chưa có.
2. Sidebar trái → **R2 Object Storage** → **Create bucket**.
   - Tên bucket: `stt-dataset` (hoặc tên khác, nhớ lại để cấu hình sau)
   - Location: Automatic
3. Vào **R2 → Manage R2 API Tokens** → **Create API Token**.
   - Quyền: **Object Read & Write**
   - Áp dụng cho bucket vừa tạo
   - Sau khi tạo, Cloudflare hiện ra:
     - `Access Key ID`
     - `Secret Access Key`
     - **Lưu lại ngay**, secret chỉ hiện 1 lần.
4. Lấy `Account ID`: vào trang chính R2 Object Storage, góc phải có
   hiển thị Account ID (chuỗi 32 ký tự hex).

Bạn sẽ có 4 thông tin:
```
R2_ACCOUNT_ID = <account id>
R2_ACCESS_KEY_ID = <access key>
R2_SECRET_ACCESS_KEY = <secret key>
R2_BUCKET_NAME = stt-dataset
```

---

## BƯỚC 2 — Đẩy code backend lên GitHub (repo riêng, KHÔNG phải repo `username.github.io`)

```bash
cd backend
git init
git add .
git commit -m "Init STT collector backend"
git branch -M main
git remote add origin https://github.com/<your-username>/stt-collector-backend.git
git push -u origin main
```

Repo này nên là **repo riêng**, khác với repo `username.github.io`.

---

## BƯỚC 3 — Deploy backend lên Render

1. Vào https://render.com → đăng ký/đăng nhập bằng GitHub.
2. **New** → **Web Service** → chọn repo `stt-collector-backend` vừa push.
3. Render tự nhận diện `Dockerfile` (nhờ có `render.yaml`/Dockerfile sẵn
   trong repo) → chọn **Runtime: Docker**.
4. Plan: **Free**.
5. Mục **Environment Variables**, thêm:

   | Key | Value |
   |---|---|
   | `R2_ACCOUNT_ID` | (account id ở bước 1) |
   | `R2_ACCESS_KEY_ID` | (access key ở bước 1) |
   | `R2_SECRET_ACCESS_KEY` | (secret key ở bước 1) |
   | `R2_BUCKET_NAME` | `stt-dataset` |
   | `ALLOWED_ORIGIN` | `https://<your-username>.github.io` |

6. Bấm **Create Web Service**. Đợi build (~2-3 phút lần đầu vì phải
   cài ffmpeg qua Dockerfile).
7. Sau khi deploy xong, Render cho bạn 1 URL dạng:
   ```
   https://stt-collector-backend.onrender.com
   ```
   Test bằng cách mở URL đó trên trình duyệt — phải thấy:
   ```json
   {"ok": true, "service": "stt-collector-backend"}
   ```

**Lưu ý:** Free tier Render sẽ "ngủ" sau ~15 phút không có người
dùng, lần truy cập tiếp theo phải đợi khoảng 30-60 giây để "thức
dậy". Frontend đã có sẵn thông báo này cho người dùng.

---

## BƯỚC 4 — Cấu hình frontend trỏ tới backend

M�� `frontend/config.js`, sửa dòng:

```js
const API_BASE_URL = "https://your-backend-name.onrender.com";
```

thành đúng URL Render thật của bạn ở Bước 3.

---

## BƯỚC 5 — Sửa 2 câu hội thoại

M�� `backend/app.py`, sửa biến `SENTENCES`:

```python
SENTENCES = [
    "Câu hội thoại thứ nhất của bạn ở đây",
    "Câu hội thoại thứ hai của bạn ở đây",
]
```

Sau khi sửa, `git push` lại để Render tự deploy bản mới (Render mặc
định tự deploy mỗi khi có commit mới trên nhánh `main`).

---

## BƯỚC 6 — Đẩy frontend lên GitHub Pages

Nếu `username.github.io` đã là một repo có sẵn:

```bash
cd frontend
cp index.html admin.html config.js /path/to/username.github.io/
cd /path/to/username.github.io
git add .
git commit -m "Add STT data collector page"
git push
```

Trang sẽ chạy ở:
```
https://<your-username>.github.io/index.html
https://<your-username>.github.io/admin.html
```

(Nếu muốn để trong thư mục con, ví dụ `/stt/`, thì copy vào thư mục
con đó và truy cập `https://<your-username>.github.io/stt/`.)

---

## BƯỚC 7 — Kiểm tra toàn bộ luồng

1. Mở `https://<your-username>.github.io/index.html`
2. Nhập tên, bấm "Bắt đầu thu âm" → cho phép trình duyệt dùng micro.
3. Ghi âm thử 1 lần → phải thấy "Đã lưu lần 1 ✓"
4. Mở `https://<your-username>.github.io/admin.html` → phải thấy
   tên vừa nhập với số lượt ghi tương ứng.
5. Vào Cloudflare R2 dashboard → bucket `stt-dataset` → phải thấy
   file `.wav` và `metadata.jsonl` xuất hiện.

---

## Cách tải toàn bộ dataset về máy để train

Sau khi thu thập xong, dùng `rclone` hoặc AWS CLI (R2 tương thích S3)
để tải cả bucket về máy local:

```bash
pip install awscli
aws configure set aws_access_key_id <R2_ACCESS_KEY_ID>
aws configure set aws_secret_access_key <R2_SECRET_ACCESS_KEY>

aws s3 sync \
  --endpoint-url https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com \
  s3://stt-dataset ./dataset_local
```

Sau lệnh này, thư mục `dataset_local/` sẽ có đầy đủ cấu trúc
`<tên_người>/sentence_1/...wav`, `sentence_2/...wav`, và file
`metadata.jsonl` chứa nhãn để bạn build manifest train/test.

---

## Troubleshooting

- **Lỗi CORS trên trình duyệt (console báo "blocked by CORS
  policy")**: kiểm tra `ALLOWED_ORIGIN` trên Render đúng domain
  GitHub Pages (có `https://`, không có dấu `/` ở cuối).
- **Upload báo lỗi 500 "Server chưa cấu hình R2"**: kiểm tra lại 4
  biến môi trường `R2_*` trên Render đã điền đúng chưa.
- **Trang trắng / không load được trên GitHub Pages**: đảm bảo cả 3
  file `index.html`, `admin.html`, `config.js` nằm cùng thư mục.
- **Ghi âm xong không thấy nút gửi / lỗi micro**: GitHub Pages chạy
  HTTPS nên trình duyệt sẽ cho phép truy cập micro bình thường;
  nếu vẫn lỗi, kiểm tra quyền micro trong cài đặt trình duyệt.
