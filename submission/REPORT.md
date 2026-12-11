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

**C1.** Trong log baseline, 137 request thành công có `total_ms` trung bình 445,9 ms và TTFT trung bình 139,0 ms. Provider giữ slot đến hết lượt sinh token. Em dùng `total_ms` để ước lượng thời gian giữ slot, với giả định thời gian xếp hàng ở baseline nhỏ. Số đo ở gateway có cả overhead. Với 6 slot của `main-large`, em ước lượng công suất khoảng `6 / 0,4459 ≈ 13,46 req/s`. [Log baseline](../results/baseline.requests.jsonl), [cấu hình slot](../vlab/provider.py#L30)

Em thử `tenant_rate_per_s = 6` trước. Ở lượt fairness chỉ dùng bucket, `shop` đạt `good_rate` 100%. Khi chạy chaos ở mức này, mỗi kịch bản `errors` và `outage` có 9 request bị `429 tenant_rate_limit`, kéo tỉ lệ thành công xuống 86,96%. Em tăng rate lên 10 req/s để có dư địa cho tải đặt ở 8 req/s của chaos. So với công suất ước lượng, 10 req/s bằng khoảng 74%. Bucket chỉ giới hạn tốc độ nạp của từng tenant. Các tenant vẫn dùng chung slot, nên em dựa vào lượt fairness để kiểm tra `shop` được phục vụ ra sao. [Fairness ở rate 6](../results/c-bucket-only/fairness.json), [chaos ở rate 6](../results/c-r6-chaos-regression/chaos.json), [tải chaos](../lab.py#L202)

Em đặt `tenant_burst = 10`, bằng lượng token nạp trong một giây, để bucket chịu được các cụm request đến gần nhau. Bucket bắt đầu đầy, nạp theo đồng hồ monotonic và dùng một khóa cho cả bước nạp, kiểm tra và trừ token. Trong lượt chỉ dùng bucket ở rate 10, `noisy` qua bucket 109 lần trong cửa sổ tải 10 giây, gần mức 110 lượt tính từ burst ban đầu và lượng nạp. Em kiểm thử hết burst, nạp lại, trần burst và nhiều luồng xin token cùng lúc. [Bucket trong policy](policy.py#L152), [fairness ở rate 10](../results/c-bucket-only-r10/fairness.json)

Với `max_inflight = 12`, em lấy hai lần số slot của model chính làm ngưỡng thử để còn chỗ cho vài request chờ. Khi p95 TTFT gần đây vượt 800 ms, policy hạ ngưỡng xuống 6. Dưới ngưỡng đó, request đã qua bucket vẫn có thể vào để các lượt thành công cập nhật p95. Khi chưa có p95, policy dùng ngưỡng 12. Gateway đọc `inflight` rồi tăng biến đếm ở hai đoạn khóa riêng, nên nhiều luồng có thể cùng qua kiểm tra và làm số request đang xử lý vượt ngưỡng. Em kiểm lại các trường hợp sát ngưỡng và việc nhận tải trở lại khi p95 hạ xuống. [Policy shedding](policy.py#L182), [kiểm tra admission](../vlab/gateway.py#L128)

**C2.** Em chạy fairness trong 10 giây với mức tải đặt cho `noisy` là 30 req/s và cho `shop` là 5 req/s. [Kịch bản fairness](../lab.py#L221)

| Lượt | `shop` good rate | `shop` p95 TTFT | Lỗi của `shop` | `noisy` good rate | `noisy` p95 TTFT | Lỗi của `noisy` | Nguồn |
|---|---:|---:|---|---:|---:|---|---|
| Starter | 11,11% | 9.978,0 ms | 5 × 504 | 4,59% | 9.910,3 ms | 28 × 429 provider, 48 × 504 | [results/before/fairness.json](../results/before/fairness.json) |
| Sau R2, trước phần C | 11,11% | 15.013,1 ms | 0 | 4,92% | 14.532,6 ms | 6 × 429 provider, 22 × 429 `breaker_open` | [results/c-before/fairness.json](../results/c-before/fairness.json) |
| Chỉ bucket, 6 req/s | 100% | 338,3 ms | 0 | 21,31% | 379,6 ms | 240 × 429 bucket | [results/c-bucket-only/fairness.json](../results/c-bucket-only/fairness.json) |
| Bucket 6 + shedding | 100% | 333,9 ms | 0 | 21,31% | 390,0 ms | 240 × 429 bucket, 0 shed | [results/c-shed/fairness.json](../results/c-shed/fairness.json) |
| Chỉ bucket, 10 req/s | 94,44% | 806,7 ms | 0 | 33,77% | 858,3 ms | 196 × 429 bucket | [results/c-bucket-only-r10/fairness.json](../results/c-bucket-only-r10/fairness.json) |
| Bucket 10 + shedding (bản cuối) | 97,22% | 391,5 ms | 1 × 503 shed | 34,10% | 438,9 ms | 196 × 429 bucket, 5 × 503 shed | [results/fairness.json](../results/fairness.json) |

Trước phần C, cả 36 request của `shop` đều thành công sau khi đã có retry và fallback. Trong số đó, 32 request có TTFT trên 800 ms. Hai tenant cùng dùng slot của model chính, nên tải dồn từ `noisy` làm `shop` phải chờ. [Log trước phần C](../results/c-before/fairness.requests.jsonl), [hàng đợi slot ở provider](../vlab/provider.py#L164)

Ở rate 10, cả hai lượt đều ghi 196 phản hồi `429 tenant_rate_limit` cho `noisy` và không có mã này ở `shop`. Khi chỉ dùng bucket, 2 request thành công của `shop` và 6 của `noisy` vượt 800 ms. Khi bật shedding, gateway trả sớm `503 shed` cho 1 request của `shop` và 5 của `noisy` trước khi gọi provider. Như vậy có ít request tranh slot hơn. Trong lượt đó, mọi phản hồi 200 đều có TTFT trong ngưỡng. p95 của `shop` giảm từ 806,7 xuống 391,5 ms, và 35/36 request của `shop` đạt cả hai điều kiện của `good_rate`, tương đương 97,22%. [Log chỉ dùng bucket](../results/c-bucket-only-r10/fairness.requests.jsonl), [log có shedding](../results/fairness.requests.jsonl)

Gateway trả `429 tenant_rate_limit` khi bucket của tenant hết token. Với `503 shed`, gateway nhìn tải chung, nên cả request đã qua bucket của `shop` cũng có thể bị từ chối. Em dùng bucket để giảm tải từ từng tenant và dùng shedding để bớt đưa request vào hàng đợi khi gateway đã bận. [Thứ tự kiểm tra ở gateway](../vlab/gateway.py#L125)

Em chạy lại chaos với policy cuối. `errors` và `outage` đều thành công 100%, với amplification lần lượt là 1,29 và 1,203. Cả hai vẫn đạt ngưỡng R2. [Kết quả hồi quy R2](../results/c-chaos-check/chaos.json)

**C3.** Khi chạy 3 replica, mỗi replica có bucket riêng cho cùng một tenant. Nếu lưu lượng trải đều qua cả ba, tenant có thể dùng tới 30 req/s và gửi dồn 30 request, gấp ba cấu hình hiện tại. Em sẽ dùng một bucket Redis chung theo tenant. Một script Lua đọc, nạp theo thời gian, kiểm tra, trừ token rồi ghi lại trong cùng thao tác nguyên tử. Như vậy, khi bucket còn một token, hai replica gọi cùng lúc chỉ có một replica lấy được token đó. [Bucket tại từng gateway](../vlab/gateway.py#L64), [rate và burst hiện tại](policy.py#L20)

Em sẽ tính quota theo token đầu vào và đầu ra vì lượng tài nguyên mỗi request dùng có thể khác nhau. Provider trong lab đã tính hạn mức theo input token. Output dài giữ slot lâu hơn, như trong baseline, với 32 token đầu ra và khoảng 307 ms trung bình từ token đầu đến token cuối. Ở production, em sẽ trừ input token khi nhận request, giữ trước quota output theo `max_tokens` và hoàn phần chưa dùng khi lượt sinh kết thúc. [Quota input của provider](../vlab/provider.py#L157), [log baseline](../results/baseline.requests.jsonl)

## Phần D: Capacity, đầu gối, Little's law

**D1.** Em so lượt ramp của starter với lượt dùng policy cuối. Ở mỗi bậc, harness phát tải open-loop trong 6 giây, chia mức tải đặt cho ba tenant. Goodput là số request trả 200 và có TTFT trong ngưỡng 800 ms chia cho 6 giây. [Cách chạy ramp](../lab.py#L239), [CSV starter](../results/before/ramp.csv), [CSV policy cuối](../results/ramp.csv)

| Tải đưa vào (req/s) | 4 | 8 | 12 | 16 | 20 | 24 | 28 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Goodput starter (req/s) | 3,50 | 6,33 | 11,83 | 6,17 | 4,17 | 5,00 | 3,00 |
| p95 TTFT starter (ms) | 157,2 | 239,0 | 531,1 | 1.479,1 | 2.291,3 | 4.056,6 | 6.383,2 |
| `good_rate` starter | 1,0 | 1,0 | 1,0 | 0,3524 | 0,2155 | 0,2069 | 0,1017 |
| Goodput policy cuối (req/s) | 3,50 | 6,33 | 11,67 | 15,17 | 15,17 | 15,00 | 15,33 |
| p95 TTFT policy cuối (ms) | 156,8 | 234,2 | 465,8 | 521,8 | 550,1 | 566,2 | 567,7 |
| `good_rate` policy cuối | 1,0 | 1,0 | 0,9859 | 0,8667 | 0,7845 | 0,6207 | 0,5198 |

Ở starter, đầu gối nằm giữa bậc 12 và 16 req/s. Goodput đạt 11,83 req/s ở bậc 12 rồi giảm còn 6,17 ở bậc 16. Tại bậc 16, toàn bộ request vẫn trả 200 và p95 TTFT đã lên 1.479,1 ms. Tải vẫn đến trong khi request đang chờ slot, nên số request nhận được token đầu trong 800 ms giảm. [CSV starter](../results/before/ramp.csv), [metadata starter](../results/before/ramp_meta.json)

Với policy cuối, em thấy đầu gối quanh bậc 16 req/s. Từ đó đến bậc 28, goodput giữ trong khoảng 15,00–15,33 req/s. Ở bậc 28, goodput là 15,33 req/s, bằng 100% `max_goodput_rps` của lượt này và đạt ngưỡng 80% của R4. Có 92 trong 177 request trả 200 và cả 92 đều có TTFT trong ngưỡng, nên `good_rate` chỉ là 0,5198. CSV ghi tổng số phản hồi 200. Em dùng số đó để đếm request thất bại, còn nguyên nhân của từng phản hồi cần log có trường `reason`. [CSV policy cuối](../results/ramp.csv), [metadata policy cuối](../results/ramp_meta.json)

Harness ghi `first_step_below_slo_rps` ở bậc đầu có `good_rate` dưới 0,99. Chỉ số này xét cả thành công lẫn TTFT trong ngưỡng. Với starter, bậc đầu dưới ngưỡng là 16 req/s. Với policy cuối, bậc đó là 12 req/s vì chỉ 70/71 request đạt cả hai điều kiện. Ở lượt chẩn đoán cùng policy, cả 71 request ở bậc 12 đều đạt và bậc đầu dưới ngưỡng là 16 req/s. [Metadata starter](../results/before/ramp_meta.json), [metadata policy cuối](../results/ramp_meta.json), [CSV lượt chẩn đoán](../results/d-diagnostic-current-policy/ramp.csv), [metadata lượt chẩn đoán](../results/d-diagnostic-current-policy/ramp_meta.json)

**D2.** Em lấy 137 request HTTP 200 ở lượt baseline starter. Mỗi request gọi `main-large` một lần và sinh 32 token. Trung bình `total_ms` là 442,7 ms, gồm TTFT 138,6 ms và khoảng 304,1 ms từ token đầu đến khi request kết thúc. Provider giữ slot suốt lượt sinh token. Em lấy `W ≈ 0,4427 s` từ `total_ms`, với giả định baseline ít phải xếp hàng. Thời gian đo ở gateway còn gồm overhead và có thể gồm thời gian chờ slot. [Log baseline starter](../results/before/baseline.requests.jsonl), [cách provider giữ slot](../vlab/provider.py#L164)

Theo `L = λ·W`, nếu dùng hết 6 slot thì thông lượng ổn định ước lượng là `6 / 0,4427 ≈ 13,6 req/s`. Goodput cực đại đo trong ramp là 15,33 req/s. Harness đợi các request hoàn thành, kể cả những request trả kết quả sau khi ngừng phát tải, rồi chia số request tốt cho 6 giây phát tải. Vì vậy em xem 15,33 req/s là kết quả của một bậc tải ngắn. CSV ramp không ghi thời gian xả hàng đợi hay số slot bận để đo phần chênh lệch. [Số slot của provider](../vlab/provider.py#L30), [cách harness đợi request](../lab.py#L111), [cách tính goodput](../lab.py#L239), [metadata ramp](../results/ramp_meta.json)

**D3.** Em lấy mức tải đặt 8 req/s cho mỗi cặp gateway và provider. Đây là bậc cao nhất có `good_rate ≥ 0,99` trong cả hai lượt dùng policy cuối. Ở bậc này, mỗi lượt phát 38 request trong 6 giây và tất cả đều đạt ngưỡng. Bậc 12 chỉ đạt ở lượt chẩn đoán, nên em dùng mốc 8 để ước lượng ban đầu. [CSV policy cuối](../results/ramp.csv), [CSV lượt chẩn đoán](../results/d-diagnostic-current-policy/ramp.csv)

Em giả định tải chia đều giữa các cặp, request có kích thước như lab (72 token đầu vào, 32 token đầu ra) và mỗi provider chạy `main-large` với 6 slot. Em giữ fallback để dự phòng. Ramp đo cả cặp, nên em ghép một gateway với một provider khi tính số lượng. Với tải 60 req/s, `ceil(60 / 8) = 8`, tức 8 replica gateway và 8 replica provider hoạt động. Nếu cần chịu mất một cặp, em bố trí 9 replica mỗi tầng để còn đủ 8 cặp sau sự cố. Đây là ước lượng từ các lượt ramp ngắn. Em sẽ kiểm lại bằng lượt tải dài hơn trước khi dùng cho production. [Log baseline starter](../results/before/baseline.requests.jsonl), [cấu hình provider](../vlab/provider.py#L30)

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Em tính burn rate bằng tỉ lệ request lỗi trong cửa sổ chia cho 1%, là phần lỗi cho phép theo SLO khả dụng 99%. Burn 1× là tốc độ dùng hết ngân sách sau 30 ngày nếu tải đều. Một luật chỉ kích hoạt khi burn của cả hai cửa sổ đều vượt ngưỡng. Cửa sổ dài giảm ảnh hưởng của các đợt lỗi ngắn. Cửa sổ ngắn cho biết lỗi gần đây còn ở mức cao hay đã giảm. Sau khi sự cố dừng, các request lỗi vẫn được tính cho đến khi trôi ra khỏi cửa sổ. [Cách harness tính burn rate](../lab.py#L305)

Với tải đều, em lấy burn rate tại ngưỡng nhân số phút của cửa sổ dài rồi chia cho 43.200 phút của 30 ngày. [Cấu hình cảnh báo](alerts.json)

| Luật | Mức báo | Cửa sổ dài / ngắn | Burn rate | Ngân sách tiêu tại ngưỡng |
|---|---|---:|---:|---:|
| `page-fast` | page | 60 / 5 phút | 14,4× | 14,4 × 60 / 43.200 = 2% |
| `page-slow` | page | 360 / 30 phút | 6× | 6 × 360 / 43.200 = 5% |
| `ticket-chronic` | ticket | 4.320 / 360 phút | 1× | 1 × 4.320 / 43.200 = 10% |

Hai luật page báo người trực khi ngân sách bị tiêu nhanh. Em dùng ticket cho lỗi kéo dài khi cả hai cửa sổ vượt 1×. Các phần trăm trong bảng là phép quy đổi tại ngưỡng. Trong replay, `budget_consumed` được tính từ số lỗi vượt mức nền và ngân sách lỗi của tổng lưu lượng 30 ngày. [Cách replay tính ngân sách đã dùng](../lab.py#L351)

Trong lượt seed 25, `fast_burn` page sau 34 phút và `slow_burn` page sau 273 phút. `chronic` chỉ mở ticket sau 2.200 phút. `blip` không tạo page hay ticket và `noise_pages` bằng 0. [results/alerts.json](../results/alerts.json)

**E2.** Khi nhận `page-fast`, em xác nhận tỉ lệ request trả mã khác 200 trong cả cửa sổ 60 phút và 5 phút đều vượt 14,4%. Em xem p95 `ttft_ms` của request thành công, rồi nhóm log JSON theo `status`, `reason` và `tenant`. Em dùng `correlation_id` để đối chiếu request với span tương ứng. [Luật page-fast](alerts.json), [các trường log và span](../vlab/gateway.py#L174)

Em xem nhóm lỗi chiếm nhiều nhất. `provider_429` là giới hạn từ provider, còn `tenant_rate_limit` là bucket của gateway đã hết token. Gateway trả `shed` khi `inflight ≥ 12`, hoặc khi p95 TTFT gần đây vượt 800 ms và `inflight ≥ 6`. `breaker_open` cho biết gateway đã bỏ qua một model. Trường này không chỉ ra breaker nào đã mở. [Xử lý request ở gateway](../vlab/gateway.py#L125), [điều kiện shedding](policy.py#L186)

Em dùng `model` và `fallback` trên các phản hồi 200 để kiểm tra `fallback-small` còn phục vụ được hay không. `attempts` đếm tổng số lượt gọi provider. Hai lượt có thể gồm một lượt gọi model chính và một lượt gọi fallback. Với request lỗi, log chung để `model = null` và `fallback = false`, nên em xem số liệu theo model ở phía provider hoặc log từng lượt gọi nếu có. Trong lượt `outage` của phần B, toàn bộ request thành công qua fallback. [Vòng gọi model](../vlab/gateway.py#L137), [kết quả chaos](../results/chaos.json)

Nếu lỗi tập trung ở model chính và fallback còn khỏe, em giữ breaker và fallback, rồi kiểm lại burn 5 phút sau khi giảm tải. Nếu cả hai model đều lỗi, em chuyển sang kênh hỗ trợ dự phòng nếu có. Với 429 từ provider hoặc lỗi tập trung ở một tenant, em nhờ chủ tenant giảm lưu lượng ở nguồn. `tenant_rate_per_s` là cấu hình chung, nên đổi tham số này sẽ tác động tới mọi tenant. Policy vẫn bỏ retry 429 trên cùng model. Nếu `shed` tăng, em ưu tiên giảm tải đưa vào gateway hoặc bổ sung công suất. [Cấu hình bucket](../vlab/gateway.py#L64), [policy retry](policy.py#L64)

Em gọi người trực thứ hai ngay nếu cả hai model đều lỗi. Nếu burn 5 phút vẫn vượt ngưỡng sau 30 phút, em báo trưởng nhóm. Với lỗi đã khoanh vùng ở provider và kéo dài quá 15 phút, em mở ticket cho provider. Em chỉ đóng sự cố sau 30 phút liên tục có tỉ lệ lỗi ở mức nền và p95 TTFT không vượt 800 ms. Page có thể tắt sớm hơn khi một trong hai cửa sổ không còn vượt 14,4×. Khi đóng, em ghi lại mốc page, biện pháp đã thực hiện và phần ngân sách đã tiêu. [Điều kiện kích hoạt luật](../lab.py#L321)

**E3.** Trong replay, `fast_burn` kéo dài 60 phút với tỉ lệ lỗi mô phỏng 25%. Sự cố tiêu 4,66% ngân sách lỗi 30 ngày. [results/alerts.json](../results/alerts.json)

| Phút mô phỏng | Sự kiện |
|---:|---|
| 7.800 | Bắt đầu sự cố theo `start_min`. |
| 7.834 | `page-fast` báo sau 34 phút theo `page_delay_min`. |
| 7.860 | Kết thúc khoảng sự cố, tính từ `start_min + duration_min`. |

Một giả thuyết là một số lượt gọi model chính trả 5xx. Em cần log từng lượt gọi để kiểm tra giả thuyết này. Replay chỉ ghi kết quả cảnh báo và số liệu tổng hợp, gồm thời điểm page. Thời điểm người trực bắt đầu xử lý không có trong replay.

Cảnh báo bắt được sự cố và lượt replay không tạo page nhiễu. Khi page đến, hơn nửa thời lượng sự cố đã trôi qua. Em muốn thử giảm độ trễ phát hiện và ghi rõ hơn lỗi xảy ra ở lượt gọi nào.

- SRE trực thử rút cửa sổ dài cho một luật page ở ngưỡng burn cao. Kiểm tra bằng `lab.py burn` xem page có đến sớm hơn, `blip` vẫn không page và `noise_pages` vẫn bằng 0.
- Nhóm platform gateway bổ sung status và model cho từng lượt gọi provider để người trực phân biệt lỗi model chính với lỗi fallback.

## Ghi chú dùng AI

Em dùng AI để lập kế hoạch đo và hỗ trợ viết báo cáo. Ở phần A, AI hỗ trợ em viết đoạn tính p95 TTFT. Ở phần B, AI hỗ trợ em sửa hai lỗi của breaker ở half-open. Ở phần C, AI hỗ trợ em cài token bucket và shedding. Ở phần D, AI hỗ trợ tính số replica. Ở phần E, AI hỗ trợ em viết phần E1–E3.
