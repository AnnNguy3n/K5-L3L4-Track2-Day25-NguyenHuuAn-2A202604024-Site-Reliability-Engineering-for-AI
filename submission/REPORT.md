# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: _(điền)_, MSSV: _(điền)_

Máy đo dùng Apple M1 Max 10 lõi, chạy macOS 15.8.3 và Python 3.12.16.

## Phần A: SLI, SLO và baseline

Trước khi chỉnh policy, em dùng `lab.py` với `--out results/before` để lưu bốn lượt `baseline`, `chaos`, `fairness` và `ramp` làm mốc so sánh. Các tệp tổng hợp đều ghi seed 25 và cùng mã SHA-256 của policy starter. Em giữ SLO đã cho, với TTFT p95 tối đa 800 ms và khả dụng 99% trong 30 ngày. [Cấu hình SLO](slo.json)

**A1.** Em đo khả dụng bằng tỉ lệ request trả HTTP 200 trên tổng số request. Với độ trễ, em đo TTFT từ lúc gateway nhận request đến khi có token đầu tiên, rồi tính p95 trên các request trả 200. Harness ghi `meets_slo: true` khi p95 TTFT ≤ 800 ms và `success_rate` ≥ 99%. [Cách harness kiểm SLO](../lab.py#L181)

Em tách TTFT và TPOT vì chúng đo hai đoạn khác nhau của câu trả lời. Hàng đợi hoặc retry có thể kéo dài thời gian chờ token đầu. Khi câu trả lời đã bắt đầu hiện, TPOT cho biết hệ thống mất trung bình bao lâu để sinh thêm một token. Nếu chỉ nhìn tổng thời gian, một câu trả lời dài có thể trông chậm dù token đầu đã đến sớm.

Ở lượt baseline hiện tại, p95 TTFT là 230,2 ms và p95 TPOT là 10,09 ms/token. Cả 137 request đều trả 200 và có TTFT trong ngưỡng, nên `success_rate` và `good_rate` đều bằng 1,0. `good_rate` là tỉ lệ request thỏa cả hai điều kiện này trên tổng số request. Lượt baseline phát tải ở mức 8 req/s trong 15 giây. Để đánh giá mục tiêu khả dụng 30 ngày, em cần tính trên toàn bộ request trong cửa sổ đó. [results/baseline.json](../results/baseline.json), [kịch bản baseline](../lab.py#L172)

**A2.** Em lọc các request HTTP 200 có `ttft_ms` từ log, sắp xếp TTFT tăng dần rồi lấy phần tử ở chỉ số `min(n - 1, int(0.95 * n))`, đếm từ 0. Đây là cách hàm `pct` của harness tính p95. [Hàm `pct`](../vlab/gateway.py#L41)

```python
import json

with open("results/baseline.requests.jsonl", encoding="utf-8") as log:
    requests = [json.loads(line) for line in log]

ttft = sorted(
    row["ttft_ms"] for row in requests
    if row["status"] == 200 and row.get("ttft_ms") is not None
)
n = len(ttft)
index = min(n - 1, int(0.95 * n))
print(n, index, ttft[index])
```

| Lượt đo ngày 11/12/2026 (ICT) | Số mẫu | Chỉ số | p95 tự tính | p95 trong tệp tổng hợp |
|---|---:|---:|---:|---|
| Baseline hiện tại, 17:52:14 ([log request](../results/baseline.requests.jsonl)) | 137 | 130 | 230,2 ms | 230,2 ms, [results/baseline.json](../results/baseline.json) |
| Mốc starter, 17:27:08 ([log request](../results/before/baseline.requests.jsonl)) | 137 | 130 | 224,0 ms | 224,0 ms, [results/before/baseline.json](../results/before/baseline.json) |

Cả hai lượt dùng cùng policy starter và seed 25. Lịch phát tải theo seed giống nhau, còn thời gian xử lý thực tế có thể dao động giữa các lượt. Khi chạy `lab.py all` với policy cuối, em sẽ tính lại p95 từ log mới và cập nhật dòng baseline hiện tại.

**A3.** Với mục tiêu khả dụng 99%, ngân sách lỗi là 1%. Trong 30 ngày có 30 × 24 × 60 = 43.200 phút. Quy ra thời gian, ngân sách tương đương 43.200 × 1% = 432 phút.

Nếu tải đều ở mức 300 request/phút, tổng tải trong 30 ngày là 43.200 × 300 = 12.960.000 request. Ngân sách lỗi khi đó là 12.960.000 × 1% = 129.600 request lỗi. Khi tính theo request, một phút sự cố vào giờ cao điểm có thể tiêu nhiều ngân sách hơn một phút lúc ít khách.

## Phần B: Resilience dưới chaos

**B1.** Bảng trước và sau khi chỉnh từng hook. Mỗi ô ghi tỉ lệ thành công, p95 TTFT và số lượt gọi provider trên mỗi request.

| Thay đổi | `errors` | `outage` | `ratelimit` |
|---|---|---|---|
| Starter | 76,81% / 157,3 ms / 1,0 | 0% / không có mẫu / 1,0 | 85,19% / 279,5 ms / 1,0 |
| _(điền)_ | _(điền)_ | _(điền)_ | _(điền)_ |

Ở lượt `outage`, cả 69 request đều trả 503 nên em không có mẫu TTFT để tính p95. Ở lượt `ratelimit`, 12 trong 81 request trả 429. [results/before/chaos.json](../results/before/chaos.json)

**B2.** Status được retry và lý do: _(điền)_

**B3.** Đánh đổi `retry-after` với TTFT ở `ratelimit`: _(điền)_

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Cách chọn `tenant_rate_per_s`, `tenant_burst`: _(điền)_

**C2.** Khi chạy starter, `shop` có good rate 11,11% và p95 TTFT 9.978,0 ms. Với `noisy`, hai số này lần lượt là 4,59% và 9.910,3 ms. `shop` còn có 5 request trả 504. Hai tenant dùng chung hàng đợi của provider, nên khi `noisy` gửi dồn dập, request của `shop` cũng phải đợi slot. [results/before/fairness.json](../results/before/fairness.json)

So sánh với lượt giới hạn tenant và trả 503 sớm _(điền)_.

**C3.** Token bucket khi có nhiều replica và bản production: _(điền)_

## Phần D: Capacity, đầu gối, Little's law

**D1.** Với starter, em thấy điểm gãy nằm giữa bậc 12 và 16 req/s. Goodput đạt đỉnh 11,83 req/s ở bậc 12. Đến bậc 16, mọi request vẫn trả 200 nhưng p95 TTFT tăng từ 531,1 lên 1.479,1 ms, kéo goodput xuống 6,17 req/s. Harness cũng ghi nhận 16 req/s là bậc đầu dưới SLO. [results/before/ramp.csv](../results/before/ramp.csv), [results/before/ramp_meta.json](../results/before/ramp_meta.json)

| Tải đưa vào (req/s) | 4 | 8 | 12 | 16 | 20 | 24 | 28 |
|---|---|---|---|---|---|---|---|
| Goodput starter (req/s) | 3,50 | 6,33 | 11,83 | 6,17 | 4,17 | 5,00 | 3,00 |

Goodput và đầu gối sau khi chỉnh policy _(điền)_.

**D2.** Kiểm Little's law: _(điền)_

**D3.** Số replica cho 60 req/s và giả định: _(điền)_

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Ngưỡng và % budget mỗi rule: _(điền)_

**E2.** Runbook cảnh báo page nhanh: _(điền)_

**E3.** Postmortem sự cố `fast_burn` (≤ 1 trang): _(điền)_

## Ghi chú dùng AI

Em dùng AI để lập kế hoạch đo và hỗ trợ viết báo cáo. Ở phần A, AI hỗ trợ em viết đoạn tính p95 TTFT.
