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

**B1.** Sau mỗi thay đổi, em chạy `lab.py chaos` và lưu kết quả vào một thư mục riêng bằng `--out`. Em giữ seed 25 và SLO 800 ms, 99%. Bước 1 và 2 vẫn dùng breaker starter. Bản breaker đầu tiên có tác dụng từ bước 3 đến bước 6. Bước 7 dùng bản đã sửa. Mỗi ô ghi tỉ lệ thành công, p95 TTFT và amplification, tức số lượt gọi provider trên mỗi request.

| Bước | `errors` (20% 503) | `outage` (`main-large` sập) | `ratelimit` (ITPM 15k) | Nguồn |
|---|---|---|---|---|
| Starter | 76,81% / 157,3 ms / 1,0 | 0% / không có mẫu / 1,0 | 85,19% / 279,5 ms / 1,0 | [results/before/chaos.json](../results/before/chaos.json) |
| 1. `is_retryable`: 408, 429, 5xx | 76,81% / 155,6 ms / 1,0 | 0% / không có mẫu / 1,0 | 85,19% / 280,2 ms / 1,0 | [results/b-step1-retryable/chaos.json](../results/b-step1-retryable/chaos.json) |
| 2. `backoff_delay`: full jitter, base 50 ms, trần 250 ms | 76,81% / 156,5 ms / 1,0 | 0% / không có mẫu / 1,0 | 85,19% / 279,4 ms / 1,0 | [results/b-step2-backoff/chaos.json](../results/b-step2-backoff/chaos.json) |
| 3. `CircuitBreaker` (bản đầu): 5 lỗi liên tiếp, `reset_s` 2 s | 76,81% / 156,5 ms / 1,0 | 0% / không có mẫu / 0,13 | 85,19% / 276,0 ms / 1,0 | [results/b-step3-breaker/chaos.json](../results/b-step3-breaker/chaos.json) |
| 4. `max_attempts` = 2 | 94,20% / 210,2 ms / 1,232 | 0% / không có mẫu / 0,203 | 88,89% / 1.099,0 ms / 1,173 | [results/b-step4-attempts/chaos.json](../results/b-step4-attempts/chaos.json) |
| 5. `fallback_model` = `fallback-small` | 100% / 177,7 ms / 1,29 | 100% / 100,1 ms / 1,203 | 90,12% / 1.156,7 ms / 1,407 | [results/b-step5-fallback/chaos.json](../results/b-step5-fallback/chaos.json) |
| 6. Bỏ 429 khỏi danh sách retry | 100% / 177,4 ms / 1,29 | 100% / 98,7 ms / 1,203 | 85,19% / 229,5 ms / 1,074 | [results/b-step6-no-retry-429/chaos.json](../results/b-step6-no-retry-429/chaos.json) |
| 7. Sửa xử lý probe khi half-open (bản cuối) | 100% / 168,4 ms / 1,29 | 100% / 106,1 ms / 1,203 | 85,19% / 221,6 ms / 1,074 | [results/chaos.json](../results/chaos.json) |

Ở bước 1 và 2, `max_attempts` vẫn là 1. Sau một lượt gọi lỗi, gateway vẫn gọi `is_retryable()`, nhưng vòng lặp đã hết lượt nên không có retry hay backoff. Khi thêm breaker ở bước 3, số lượt gọi provider trong `outage` giảm từ 69 xuống 9 trên cùng 69 request. Breaker mở sau 5 lỗi liên tiếp và cho một request thăm dò sau 2 giây. Lượt này chưa có fallback nên các request vẫn lỗi. [Bước 2](../results/b-step2-backoff/chaos.json), [bước 3](../results/b-step3-breaker/chaos.json)

Ở bước 4, em cho phép một lần retry mỗi model. Trong `errors`, số request lỗi giảm từ 16 ở starter xuống 4, còn amplification tăng từ 1,0 lên 1,232. Sau khi bật `fallback-small` ở bước 5, cả 69 request trong `outage` đều thành công. Có 62 request đi thẳng sang fallback, mỗi request gọi provider một lần. Bảy request còn lại gọi `main-large` hai lần rồi sang fallback, đưa tổng số lượt gọi lên 83. [Starter](../results/before/chaos.json), [bước 4](../results/b-step4-attempts/chaos.json), [log `outage` ở bước 5](../results/b-step5-fallback/chaos-outage.requests.jsonl)

Em bỏ retry 429 ở bước 6 sau khi so hai lượt `ratelimit` trong B3. Ở bước 7, em sửa hai lỗi khi breaker ở trạng thái half-open. Bản đầu có thể đóng breaker khi nhận kết quả thành công đến muộn từ một request cũ. Nó cũng có thể cấp probe thứ hai khi probe đầu chờ quá `request_timeout_s` và vẫn chưa báo kết quả. Bản sửa nhớ luồng được cấp probe. Chỉ kết quả từ luồng này mới quyết định đóng hay mở lại breaker khi probe đang chạy. Em kiểm lại hai ca lỗi và thử cho nhiều luồng gọi `allow()` cùng lúc sau `reset_s`. [Bước 6](../results/b-step6-no-retry-429/chaos.json), [mã breaker](policy.py#L112)

Em giữ ngưỡng 5 lỗi liên tiếp, thời gian chờ 2 giây và tối đa 2 lượt gọi mỗi model. Ở lượt cuối, `errors` thành công cả 69 request, trong đó 5 request dùng fallback. `outage` cũng thành công cả 69 request và dùng 83 lượt gọi provider. Amplification là 1,29 ở `errors` và 1,203 ở `outage`. Cả hai đạt ngưỡng R2. Tệp kết quả cuối ghi seed 25 và SHA-256 khớp policy đang dùng. Lượt `b-final-repeat` thuộc bản breaker trước khi sửa. [results/chaos.json](../results/chaos.json), [results/b-final-repeat/chaos.json](../results/b-final-repeat/chaos.json)

**B2.** Em cho retry các mã 408, 500, 502, 503 và 504 vì một lượt gọi sau có thể thành công nếu lỗi tạm thời đã hết. `is_retryable()` nhận status từ kết quả `call_provider()`. Đó có thể là mã HTTP do provider trả hoặc mã do gateway gán, như 504 khi lời gọi gặp lỗi kết nối và 502 khi phản hồi không có token. Nếu key gateway sai, request bị trả `401 bad_api_key` ngay ở bước xác thực, trước khi vào breaker hoặc gọi provider. [Lời gọi provider](../vlab/gateway.py#L78), [xác thực ở gateway](../vlab/gateway.py#L118)

Với lỗi 400 do request sai hoặc 401/403 do xác thực và quyền ở provider, gửi lại cùng request không giải quyết được lỗi. Retry làm người dùng chờ lâu hơn và tốn thêm lượt gọi. Gateway gọi `record(False)` sau mỗi lượt thất bại, nên retry các lỗi này còn có thể làm breaker mở sớm và ảnh hưởng các tenant dùng chung model. [Vòng retry của gateway](../vlab/gateway.py#L147)

Em dùng full jitter `U(0, min(0,25 s, 0,05 s × 2^(n−1)))`, với `n` là số thứ tự lượt retry, đếm từ 1. Lượt đầu chờ ngẫu nhiên tối đa 50 ms và trần backoff là 250 ms. Khoảng chờ ngẫu nhiên giúp các lượt retry bớt dồn vào cùng một thời điểm. Nếu có `retry-after`, hàm dùng giá trị đó làm mức chờ tối thiểu. [Hàm backoff](policy.py#L40)

**B3.** Em so hai lượt `ratelimit` dùng cùng breaker, fallback và `max_attempts` bằng 2. Khác biệt giữa hai lượt là cách xử lý 429.

| Phương án | success | good | p95 TTFT | Request trả 429 | amplification | Nguồn |
|---|---:|---:|---:|---:|---:|---|
| Retry 429, chờ đúng `retry-after` | 90,12% | 81,48% | 1.156,7 ms | 8 | 1,407 | [results/b-step5-fallback/chaos.json](../results/b-step5-fallback/chaos.json) |
| Không retry 429 | 85,19% | 85,19% | 229,5 ms | 12 | 1,074 | [results/b-step6-no-retry-429/chaos.json](../results/b-step6-no-retry-429/chaos.json) |

Provider yêu cầu chờ ít nhất 1 giây khi trả 429. Riêng thời gian chờ đã vượt ngưỡng TTFT 800 ms. Trong hai lượt trên, retry 429 tăng tỉ lệ thành công thêm 4,93 điểm phần trăm. `good_rate` giảm từ 85,19% xuống 81,48%, p95 TTFT tăng từ 229,5 lên 1.156,7 ms và amplification tăng từ 1,074 lên 1,407. [Cách provider trả `retry-after`](../vlab/provider.py#L157), [bước 5](../results/b-step5-fallback/chaos.json), [bước 6](../results/b-step6-no-retry-429/chaos.json)

Em bỏ retry 429 trên cùng model vì lượt thử này có `good_rate` cao hơn và ít lượt gọi provider hơn. `is_retryable()` chỉ nhận status, nên em áp dụng quyết định này cho cả mã 429. Gateway vẫn có thể thử `fallback-small` nếu breaker cho qua. Hai model dùng chung hạn mức input token theo key, nên fallback cũng có thể nhận 429. [Vòng gọi model của gateway](../vlab/gateway.py#L137), [bucket của provider](../vlab/provider.py#L157)

Ở lượt cuối, p95 TTFT của `ratelimit` là 221,6 ms. Trong 12 request trả 429, 6 request gọi cả model chính và fallback. Sáu request còn lại gặp breaker của model chính đang mở nên chỉ gọi fallback. Tính cả 69 request thành công với một lượt gọi, tổng số lượt gọi provider là 87, tương ứng amplification 1,074. [results/chaos.json](../results/chaos.json), [log `ratelimit` lượt cuối](../results/chaos-ratelimit.requests.jsonl)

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

Em dùng AI để lập kế hoạch đo và hỗ trợ viết báo cáo. Ở phần A, AI hỗ trợ em viết đoạn tính p95 TTFT. Ở phần B, AI hỗ trợ em sửa hai lỗi của breaker ở half-open.
