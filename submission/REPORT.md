# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: _(điền)_, MSSV: _(điền)_

Máy đo dùng Apple M1 Max 10 lõi, chạy macOS 15.8.3 và Python 3.12.16.

## Phần A: SLI, SLO và baseline

Trước khi chỉnh policy, em dùng `lab.py` với `--out results/before` để lưu bốn lượt `baseline`, `chaos`, `fairness` và `ramp` làm mốc so sánh. Các tệp tổng hợp đều ghi seed 25 và cùng mã SHA-256 của policy starter. Em giữ SLO đã cho, với TTFT p95 tối đa 800 ms và khả dụng 99% trong 30 ngày. [Cấu hình SLO](slo.json)

**A1.** SLI đã chọn và lý do tách TTFT/TPOT: _(điền)_

**A2.** Em lấy TTFT của 137 request trả HTTP 200 trong lượt starter, sắp xếp tăng dần và lấy giá trị ở chỉ số `int(0.95 * 137)`, đếm từ 0. Kết quả là 224,0 ms, khớp với p95 trong tệp tổng hợp. Cả 137 request đều thành công và p95 TPOT là 9,97 ms. [results/before/baseline.requests.jsonl](../results/before/baseline.requests.jsonl), [results/before/baseline.json](../results/before/baseline.json)

Đối chiếu p95 TTFT của lượt chạy với policy cuối trong `results/baseline.json` _(điền)_.

**A3.** Error budget 30 ngày (phút, số request lỗi ở 300 req/phút): _(điền)_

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

Em dùng AI để lập kế hoạch đo ban đầu và hỗ trợ viết báo cáo.
