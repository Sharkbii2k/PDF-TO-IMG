# ASN Tool GM

Web tool chuyển PDF sang ảnh, phân loại CPT / OP / GP, xuất ZIP theo ETA gần nhất.

## Tính năng

- Add từ 1 đến 100 PDF mỗi lượt
- Chuyển từng PDF sang ảnh PNG theo tỉ lệ A4, giữ toàn bộ nội dung trang
- Phân loại theo **Line No trong bảng dữ liệu**:
  - **CPT**: có Line No là `C2`
  - **OP**: có Line No là `C1`
  - **GP**: có Line No là `D2` hoặc `GP`
- Không lấy chữ `D2` nằm trong địa chỉ
- Tạo ZIP riêng cho từng nhóm
- Tên ZIP theo ETA gần nhất của nhóm, dạng:
  - `CPT_10-00_01012026.zip`
  - `OP_08-30_02012026.zip`
  - `GP_14-15_05012026.zip`
- Xử lý cuốn chiếu để phù hợp Render gói Free
- Giao diện màn hình dọc kiểu iPhone, tab gọn, có thanh tiến trình

> Lưu ý: giờ trong tên file dùng dấu `-` thay cho `:` để tránh lỗi tải file trên Windows.

## Chạy local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Mở `http://127.0.0.1:8000`

## Deploy lên Render

Render hỗ trợ web service và Docker deploy, đồng thời cho phép khai báo Blueprint bằng `render.yaml`. citeturn121388search0turn121388search1turn121388search2turn121388search3

### Cách nhanh nhất

1. Tạo repo GitHub mới.
2. Upload toàn bộ file trong project này lên **root** của repo.
3. Vào Render → **New +** → **Blueprint** hoặc **Web Service**.
4. Kết nối repo GitHub.
5. Nếu dùng Blueprint, Render sẽ đọc file `render.yaml` tự động. `render.yaml` là file chuẩn để khai báo service trong repo gốc. citeturn121388search2
6. Nếu tạo Web Service thủ công:
   - Runtime: **Docker**
   - Plan: **Free**
   - Render sẽ build từ `Dockerfile`, vì Render hỗ trợ build và deploy trực tiếp từ Dockerfile trong repo. citeturn121388search1
7. Deploy xong là chạy.

## Cấu trúc

```text
app/
  main.py
  templates/index.html
  static/css/style.css
  static/js/app.js
requirements.txt
Dockerfile
render.yaml
README.md
```
