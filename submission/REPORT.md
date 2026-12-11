# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: Nguyễn Hữu An, MSSV: 2A202604024

Em đo trên Apple M1 Max 10 lõi, macOS 15.8.3, Python 3.12.16.

## Phần A: SLI, SLO và baseline

Em giữ SLO p95 TTFT ≤ 800 ms và khả dụng 99% trong 30 ngày. Trước khi sửa policy, em lưu `baseline`, `chaos`, `fairness` và `ramp` vào `results/before/`. Sau khi chốt policy và cảnh báo, em chạy `lab.py all` để lấy bộ số đo cuối. Các tệp tổng hợp ghi seed 25 và SHA-256 của policy cuối, riêng kết quả burn còn ghi SHA-256 của cấu hình cảnh báo. [SLO](slo.json), [mốc starter](../results/before/), [kết quả cuối](../results/)

**A1.** Em đo khả dụng bằng số request HTTP 200 chia cho tổng số request. TTFT đo từ lúc gateway nhận request đến token đầu, rồi lấy p95 trên các request 200. Hàng đợi và retry có thể làm TTFT tăng. Sau token đầu, TPOT đo thời gian trung bình giữa các token. Tổng thời gian còn phụ thuộc vào độ dài câu trả lời nên em tách hai số này.

Baseline cuối phát tải đặt 8 req/s trong 15 giây. Trong 137 request, 136 trả 200 và đều có TTFT ≤ 800 ms. Request còn lại gặp `429 tenant_rate_limit` khi tải đến dồn nhanh hơn bucket 10 req/s, burst 10, kịp nạp. Cả `success_rate` và `good_rate` đều bằng 0,9927, p95 TPOT là 10,39 ms/token. Lượt này đạt hai ngưỡng của harness. Để đánh giá khả dụng 30 ngày, em cần đủ số liệu trong cửa sổ đó. [Tổng hợp](../results/baseline.json), [log](../results/baseline.requests.jsonl), [span](../results/baseline.spans.jsonl)

**A2.** Em tính lại p95 bằng cách lấy TTFT của các request 200, sắp xếp tăng dần và lấy chỉ số như hàm `pct` của harness. [Hàm pct](../vlab/gateway.py#L41)

```python
import json

with open("results/baseline.requests.jsonl", encoding="utf-8") as log:
    rows = [json.loads(line) for line in log]
ttft = sorted(r["ttft_ms"] for r in rows if r["status"] == 200 and r["ttft_ms"] is not None)
i = min(len(ttft) - 1, int(0.95 * len(ttft)))
print(len(ttft), i, ttft[i])
```

| Lượt đo | Mẫu | Chỉ số | p95 tự tính | p95 tổng hợp | Nguồn |
|---|---:|---:|---:|---:|---|
| Starter | 137 | 130 | 224,0 ms | 224,0 ms | [Log](../results/before/baseline.requests.jsonl), [JSON](../results/before/baseline.json) |
| Policy cuối | 136 | 129 | 214,8 ms | 214,8 ms | [Log](../results/baseline.requests.jsonl), [JSON](../results/baseline.json) |

Cả hai lượt đều khớp tệp tổng hợp. Lượt cuối hụt một mẫu TTFT vì request 429 kết thúc trước khi gọi provider.

**A3.** Ngân sách lỗi là 1% của 30 ngày. `30 × 24 × 60 × 1% = 432` phút. Ở tải đều 300 request/phút, ngân sách là `43.200 × 300 × 1% = 129.600` request lỗi. Một phút sự cố lúc cao điểm có thể tiêu nhiều ngân sách theo request hơn lúc ít khách.

## Phần B: Retry, breaker và fallback

**B1.** Em đo lại sau từng thay đổi với seed 25. Lượt bước 7 ban đầu bị ghi đè khi chạy `lab.py all`, nên em lấy policy của commit `c71ce54` (SHA-256 bắt đầu bằng `f8669e83`) và tái đo vào thư mục riêng. Mỗi ô ghi success (%), p95 TTFT (ms) và amplification (lượt gọi provider trên mỗi request). Ký hiệu `∅` nghĩa là không có mẫu TTFT.

| Bước | `errors` | `outage` | `ratelimit` | Nguồn |
|---|---:|---:|---:|---|
| Starter | 76,81 / 157,3 / 1,0 | 0 / ∅ / 1,0 | 85,19 / 279,5 / 1,0 | [Starter](../results/before/chaos.json) |
| 1. `is_retryable` | 76,81 / 155,6 / 1,0 | 0 / ∅ / 1,0 | 85,19 / 280,2 / 1,0 | [Bước 1](../results/b-step1-retryable/chaos.json) |
| 2. `backoff_delay` | 76,81 / 156,5 / 1,0 | 0 / ∅ / 1,0 | 85,19 / 279,4 / 1,0 | [Bước 2](../results/b-step2-backoff/chaos.json) |
| 3. `CircuitBreaker` | 76,81 / 156,5 / 1,0 | 0 / ∅ / 0,13 | 85,19 / 276,0 / 1,0 | [Bước 3](../results/b-step3-breaker/chaos.json) |
| 4. `max_attempts` = 2 | 94,20 / 210,2 / 1,232 | 0 / ∅ / 0,203 | 88,89 / 1.099,0 / 1,173 | [Bước 4](../results/b-step4-attempts/chaos.json) |
| 5. `fallback-small` | 100 / 177,7 / 1,29 | 100 / 100,1 / 1,203 | 90,12 / 1.156,7 / 1,407 | [Bước 5](../results/b-step5-fallback/chaos.json) |
| 6. Bỏ retry 429 | 100 / 177,4 / 1,29 | 100 / 98,7 / 1,203 | 85,19 / 229,5 / 1,074 | [Bước 6](../results/b-step6-no-retry-429/chaos.json) |
| 7. Sửa half-open, tái đo | 100 / 172,5 / 1,29 | 100 / 101,4 / 1,203 | 85,19 / 228,0 / 1,074 | [Bước 7](../results/b-step7-breaker-fix/chaos.json) |
| Policy cuối có bucket và shedding | 100 / 224,7 / 1,29 | 100 / 104,9 / 1,203 | 85,19 / 221,9 / 1,074 | [Cuối](../results/chaos.json) |

Bước 1 cho retry 408, 429 và 5xx, bước 2 thêm jitter. Cả hai vẫn chỉ có một lượt gọi mỗi model nên chưa phát sinh retry. Breaker ở bước 3 mở sau 5 lỗi liên tiếp và đợi 2 giây trước khi cho probe. Trong `outage`, số lượt gọi giảm từ 69 xuống 9 mà chưa cứu được request nào vì lúc đó chưa có fallback. Với hai lượt gọi mỗi model ở bước 4, `errors` giảm từ 16 xuống 4 request lỗi. Khi bật fallback ở bước 5, cả 69 request `outage` thành công, trong đó 62 đi thẳng sang model nhỏ. [Log outage bước 5](../results/b-step5-fallback/chaos-outage.requests.jsonl)

Ở bước 7, em sửa breaker để kết quả đến muộn của request cũ không đóng nhầm breaker và chỉ luồng đã được cấp probe mới quyết định trạng thái half-open. Khi luồng probe còn chạy, breaker không cấp probe thứ hai chỉ vì hết giờ chờ. Ở lượt cuối, `errors` và `outage` đều thành công 69/69, với 5 và 69 request qua fallback. Amplification của cả hai dưới 1,6. [Mã breaker](policy.py#L112), [kết quả cuối](../results/chaos.json)

**B2.** Em retry 408, 500, 502, 503 và 504 vì lỗi tạm thời có thể hết ở lượt tiếp theo. Chẳng hạn, gateway gán 504 khi lỗi kết nối và 502 khi provider trả 200 mà thiếu token. Với 400 do request sai, 401/403 do xác thực hoặc quyền, gửi lại cùng request chỉ tăng tải và thời gian chờ. Gateway ghi một lỗi cho breaker sau mỗi lượt gọi thất bại, nên retry các lỗi này còn có thể làm breaker mở sớm. Key gateway sai bị chặn trước khi gọi provider. [Policy retry](policy.py#L61), [gateway](../vlab/gateway.py#L78)

Em dùng full jitter `U(0, min(0,25 s, 0,05 s × 2^(n−1)))`, với lượt retry đầu có `n = 1`. Khoảng chờ ngẫu nhiên giúp các lượt retry bớt dồn cùng lúc. Nếu có `retry-after`, hàm lấy giá trị đó làm thời gian chờ tối thiểu. [Hàm backoff](policy.py#L40)

**B3.** Em so `ratelimit` ở hai lượt có cùng breaker, fallback và tối đa hai lần gọi mỗi model.

| Phương án | Success | Good rate | p95 TTFT | Số 429 | Amplification | Nguồn |
|---|---:|---:|---:|---:|---:|---|
| Retry theo `retry-after` | 90,12% | 81,48% | 1.156,7 ms | 8 | 1,407 | [Bước 5](../results/b-step5-fallback/chaos.json) |
| Bỏ retry 429 | 85,19% | 85,19% | 229,5 ms | 12 | 1,074 | [Bước 6](../results/b-step6-no-retry-429/chaos.json) |

Chờ ít nhất 1 giây đã vượt ngưỡng TTFT 800 ms. Retry 429 tăng success thêm 4,93 điểm phần trăm nhưng làm good rate giảm và số lượt gọi tăng. Em bỏ retry 429 trên cùng model để giữ nhiều request trong ngưỡng hơn. Gateway vẫn có thể thử fallback, nhưng hai model dùng chung hạn mức input token theo key. Lượt cuối có 69 request thành công với một lượt gọi. Trong 12 request trả 429, 6 gọi hai lần và 6 có `breaker_open` chỉ gọi một lần. [Bucket provider](../vlab/provider.py#L157), [log lượt cuối](../results/chaos-ratelimit.requests.jsonl)

## Phần C: Cô lập tenant và load shedding

**C1.** Từ 6 slot và thời gian giữ slot ước lượng ở D2, em lấy công suất tham chiếu khoảng 13,6 req/s. Ở rate 6 req/s, `shop.good_rate` đạt 100% trong fairness chỉ dùng bucket, nhưng `errors` và `outage` mỗi lượt bị 9 mã 429 của bucket, còn 86,96% thành công. Em chọn `tenant_rate_per_s = 10`, khoảng 74% công suất ước lượng, để chừa chỗ cho tải Poisson đặt 8 req/s của chaos. Em đặt `tenant_burst = 10`, bằng một giây nạp, để chịu được cụm request đến gần nhau. `noisy` qua bucket 109 lần trong cửa sổ 10 giây ở lượt rate 10 chỉ dùng bucket. [Fairness rate 6](../results/c-bucket-only/fairness.json), [chaos rate 6](../results/c-r6-chaos-regression/chaos.json), [fairness rate 10](../results/c-bucket-only-r10/fairness.json)

Em thử ngưỡng `max_inflight = 12`, gấp đôi số slot để chừa chỗ chờ. Khi p95 TTFT gần đây vượt 800 ms, policy hạ ngưỡng xuống 6 để giảm hàng đợi. Các lượt nhận dưới ngưỡng giúp cập nhật p95 khi tải giảm. Gateway đọc rồi tăng `inflight` ở hai đoạn khóa riêng, nên nhiều luồng cùng qua kiểm tra có thể làm số đang xử lý vượt ngưỡng. [Policy](policy.py#L182), [admission](../vlab/gateway.py#L125)

**C2.** Fairness phát tải cho `shop` ở 5 req/s và `noisy` ở 30 req/s trong 10 giây. Hai cột tenant ghi good rate và p95 TTFT.

| Lượt | `shop` | `noisy` | Lỗi ghi nhận | Nguồn |
|---|---:|---:|---|---|
| Starter | 11,11% / 9.978,0 ms | 4,59% / 9.910,3 ms | Shop: 5 × 504. Noisy: 28 × 429 provider, 48 × 504 | [Starter](../results/before/fairness.json) |
| Sau R2 | 11,11% / 15.013,1 ms | 4,92% / 14.532,6 ms | Noisy: 6 × 429 provider, 22 × 429 breaker | [Trước C](../results/c-before/fairness.json) |
| Bucket 6 | 100% / 338,3 ms | 21,31% / 379,6 ms | Noisy: 240 × 429 bucket | [Bucket 6](../results/c-bucket-only/fairness.json) |
| Bucket 6 + shedding | 100% / 333,9 ms | 21,31% / 390,0 ms | Noisy: 240 × 429 bucket | [Shed 6](../results/c-shed/fairness.json) |
| Bucket 10 | 94,44% / 806,7 ms | 33,77% / 858,3 ms | Noisy: 196 × 429 bucket | [Bucket 10](../results/c-bucket-only-r10/fairness.json) |
| Bucket 10 + shedding | 97,22% / 399,3 ms | 34,10% / 421,3 ms | Shop: 1 × 503 shed. Noisy: 196 × 429 bucket, 5 × 503 shed | [Cuối](../results/fairness.json) |

Trước phần C, `shop` trả 200 cho cả 36 request mà 32 request vẫn chậm hơn 800 ms vì phải tranh slot với `noisy`. Ở rate 10, chỉ dùng bucket thì 2 request `shop` và 6 request `noisy` trả 200 nhưng trễ. Khi bật shedding, gateway trả sớm 503 cho 6 request trước khi gọi provider. Các request còn lại ít phải tranh slot hơn, mọi phản hồi 200 đều trong ngưỡng và `shop` có 35/36 request tốt. Bucket trả 429 theo quota riêng, còn shedding xét tải chung nên có thể từ chối cả `shop`. [Log trước C](../results/c-before/fairness.requests.jsonl), [log bucket 10](../results/c-bucket-only-r10/fairness.requests.jsonl), [log cuối](../results/fairness.requests.jsonl)

**C3.** Ba gateway giữ ba bucket riêng có thể cho cùng tenant tới 30 req/s, burst 30 nếu tải chia đều. Em sẽ dùng một bucket Redis chung theo tenant. Một script Lua đọc, nạp, kiểm tra và trừ quota trong cùng thao tác để hai replica không lấy cùng token cuối. Em sẽ trừ input token khi nhận request, giữ trước quota output theo `max_tokens` rồi hoàn phần chưa dùng. Output dài giữ slot lâu hơn, còn provider trong lab đã áp quota theo input token. [Bucket gateway](../vlab/gateway.py#L64), [quota provider](../vlab/provider.py#L157)

## Phần D: Đầu gối tải và sizing

**D1.** Mỗi bậc ramp phát tải open-loop trong 6 giây, chia tải cho ba tenant. Em so goodput, tức số request trả 200 đúng ngưỡng TTFT trên mỗi giây phát tải. [CSV starter](../results/before/ramp.csv), [CSV cuối](../results/ramp.csv)

| Tải đặt (req/s) | 4 | 8 | 12 | 16 | 20 | 24 | 28 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Goodput starter (req/s) | 3,50 | 6,33 | 11,83 | 6,17 | 4,17 | 5,00 | 3,00 |
| Goodput cuối (req/s) | 3,50 | 6,33 | 11,67 | 15,17 | 15,17 | 15,00 | 15,17 |
| p95 TTFT starter (ms) | 157,2 | 239,0 | 531,1 | 1.479,1 | 2.291,3 | 4.056,6 | 6.383,2 |
| p95 TTFT cuối (ms) | 157,9 | 230,2 | 480,2 | 546,9 | 542,1 | 551,7 | 569,8 |

Đầu gối starter nằm giữa 12 và 16 req/s. Ở bậc 16, mọi request vẫn trả 200, nhưng p95 TTFT lên 1.479,1 ms khi hàng đợi phình ra và goodput rơi còn 6,17 req/s. Policy cuối chững quanh bậc 16 rồi giữ goodput 15,00–15,17 req/s. Ở bậc 28, goodput 15,17 req/s bằng 100% mức đỉnh, qua ngưỡng 80% của R4. Có 92/177 request trả 200 và 91 request đúng ngưỡng TTFT, nên `good_rate` chỉ còn 0,5141. p95 của các phản hồi thành công vẫn ở 569,8 ms, phù hợp với mục tiêu giảm xếp hàng ở C2. [CSV starter](../results/before/ramp.csv), [CSV cuối](../results/ramp.csv)

`first_step_below_slo_rps` đánh dấu bậc đầu có `good_rate < 0,99`. Starter xuống dưới ngưỡng ở bậc 16. Policy cuối xuống ở bậc 12 với 70/71 request tốt. Lượt chẩn đoán cùng policy đạt 71/71 ở bậc 12 và xuống dưới ngưỡng ở bậc 16. [Metadata starter](../results/before/ramp_meta.json), [metadata cuối](../results/ramp_meta.json), [lượt chẩn đoán](../results/d-diagnostic-current-policy/ramp.csv)

**D2.** Trong 137 request 200 của baseline starter, `total_ms` trung bình 442,7 ms, gồm TTFT 138,6 ms và 304,1 ms sau token đầu. Provider giữ slot đến hết lượt sinh. Em lấy `W ≈ 0,4427 s`, giả định baseline ít phải chờ slot, dù số đo tại gateway có cả overhead. Theo `L = λ·W`, 6 slot cho khoảng `6 / 0,4427 ≈ 13,6 req/s`. Goodput đỉnh đo được là 15,17 req/s. Harness đợi request hoàn thành cả sau khi ngừng phát tải rồi vẫn chia cho 6 giây, nên bậc tải ngắn có thể cho goodput cao hơn ước lượng ổn định. [Log starter](../results/before/baseline.requests.jsonl), [slot provider](../vlab/provider.py#L164), [harness](../lab.py#L239), [metadata cuối](../results/ramp_meta.json)

**D3.** Em lấy bậc đặt 8 req/s cho mỗi cặp gateway và provider. Đây là bậc cao nhất đạt `good_rate ≥ 0,99` ở cả hai lượt dùng policy cuối, cùng có 38/38 request tốt trong 6 giây. Em giả định tải chia đều, mỗi request có kích thước như lab (72 token vào, 32 token ra) và mỗi provider có 6 slot `main-large`. Với tải 60 req/s, `ceil(60 / 8) = 8`, nên em cần 8 gateway và 8 provider hoạt động theo cặp. Nếu cần chịu mất một cặp thì bố trí 9 replica mỗi tầng. Em sẽ đo tải dài hơn để kiểm lại ước lượng này trước khi dùng ở production. [CSV cuối](../results/ramp.csv), [lượt chẩn đoán](../results/d-diagnostic-current-policy/ramp.csv), [log starter](../results/before/baseline.requests.jsonl)

## Phần E: Burn rate, runbook và postmortem

**E1.** Burn rate là tỉ lệ lỗi chia cho 1%, phần lỗi cho phép. Luật chỉ kích hoạt khi cả hai cửa sổ vượt ngưỡng. Cửa sổ dài lọc các đợt lỗi ngắn, cửa sổ ngắn cho biết lỗi gần đây còn cao. Với tải đều, phần ngân sách tiêu tại ngưỡng là burn rate nhân số phút cửa sổ dài chia cho 43.200 phút. [Luật cảnh báo](alerts.json), [cách tính](../lab.py#L305)

| Luật | Cửa sổ dài / ngắn (phút) | Burn rate | Ngân sách tại ngưỡng |
|---|---:|---:|---:|
| `page-fast` | 60 / 5 | 14,4× | 14,4 × 60 / 43.200 = 2% |
| `page-slow` | 360 / 30 | 6× | 6 × 360 / 43.200 = 5% |
| `ticket-chronic` | 4.320 / 360 | 1× | 1 × 4.320 / 43.200 = 10% |

Ở 1×, nếu tải đều thì hết ngân sách sau 30 ngày. Em dùng page cho burn nhanh và ticket để theo dõi lỗi kéo dài. Replay tính ngân sách thực từ lỗi vượt mức nền và tổng lưu lượng 30 ngày. `fast_burn` page sau 34 phút, `slow_burn` sau 273 phút. `chronic` chỉ mở ticket sau 2.200 phút, `blip` không page và `noise_pages = 0`. [Kết quả replay](../results/alerts.json), [cách tính ngân sách replay](../lab.py#L351)

**E2. Runbook page-fast.** Em xem dashboard để xác nhận tỉ lệ request trả mã khác 200 vượt 14,4% ở cả cửa sổ 60 và 5 phút. Em xem p95 `ttft_ms` của các request thành công, nhóm log theo `tenant`, `status`, `reason` rồi nối request với span bằng `correlation_id`. `provider_429` là quota upstream, `tenant_rate_limit` là quota tại gateway, `shed` là quá ngưỡng tải chung. `breaker_open` cho biết có model bị bỏ qua. Với phản hồi 200, em xem `model` và `fallback`. `attempts` đếm tổng lượt gọi provider, nên để xác định lượt nào lỗi em xem số liệu theo model phía provider hoặc log từng lượt gọi. [Gateway và span](../vlab/gateway.py#L118), [luật page-fast](alerts.json)

Nếu lỗi tập trung ở model chính, em kiểm tra fallback rồi giữ breaker và luồng sang `fallback-small` nếu còn khỏe. Trong lượt `outage`, fallback đã phục vụ 69/69 request. Với 429 hoặc tải dồn từ một tenant, em nhờ chủ tenant giảm lưu lượng ở nguồn vì đổi rate trong lab ảnh hưởng mọi tenant. Nếu `shed` tăng, em giảm tải vào gateway hoặc bổ sung slot. Sau mỗi bước em xem lại burn 5 phút và p95 TTFT. [Kết quả outage](../results/chaos.json), [quota gateway](../vlab/gateway.py#L64)

Em gọi người trực thứ hai ngay nếu cả hai model lỗi và dùng kênh dự phòng nếu có. Nếu burn 5 phút vẫn vượt ngưỡng sau 30 phút, em báo trưởng nhóm. Nếu đã khoanh vùng lỗi ở provider và kéo dài quá 15 phút, em mở ticket phía provider. Em đóng sự cố sau 30 phút liên tục có tỉ lệ lỗi về mức nền và p95 TTFT ≤ 800 ms, rồi ghi lại mốc page, biện pháp và ngân sách đã tiêu. Page có thể tắt sớm hơn khi một cửa sổ về ngưỡng.

**E3. Postmortem fast_burn.** Replay mô phỏng 25% lỗi trong 60 phút, tiêu 4,66% ngân sách lỗi 30 ngày. Sự cố bắt đầu ở phút 7.800, `page-fast` báo ở phút 7.834 và khoảng sự cố kết thúc ở phút 7.860. [Kết quả replay](../results/alerts.json)

Em đặt giả thuyết model chính trả 5xx. Để kiểm tra, em cần status và model của từng lượt gọi. Replay ghi thời điểm page, còn thời điểm người trực bắt đầu xử lý chưa có số liệu. Cảnh báo bắt được sự cố với 0 page nhiễu, nhưng mất 34 trong 60 phút mới báo.

- SRE trực thử rút cửa sổ dài của một luật page ngưỡng cao. Chạy lại `lab.py burn` để xem page có sớm hơn mà `blip` vẫn không page và `noise_pages` vẫn bằng 0.
- Nhóm platform gateway bổ sung status và model cho từng lượt gọi để phân biệt lỗi ở model chính và fallback.

## Ghi chú dùng AI
