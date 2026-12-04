# Report C-M1 — DoMinhHoang-2A202603554

Frozen at `2026-12-04T13:22:41+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (git, dirty=False)

## 0. Pre-flight
- Benchmark pin verified: **True** (tree `f41886b8be0205b2…`)
- Harness matches instructor release `3f9d2c61b8a0`: **True**
- Dependencies match requirements.lock: **True** (Python 3.13.7)
- Slice checksums: retail_dev_task_ids.json=True, bfcl_fallback_task_ids.json=True, reference_score.json=True
- Pilot (3 tasks, n=1, cap $2): problems = none
- Fallback to BFCL multi-turn: **False** — Stay on tau2-bench retail: longest continuous simulator failure streak = 12.0 min (2026-12-03T12:40:00+07:00 -> 2026-12-03T12:52:00+07:00) vs threshold > 15.0 min; spend 0.00 USD vs budget 15.00 USD.

## 1. Audit of the 60-trajectory calibration slice (Gate 1)
| audit_label | count | share |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Double audit (6 trajectories = 10 %): Cohen's κ = **0.3571**

| trajectory_id | primary_label | peer_label | final_label | rule |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ambiguity-wins |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | agree |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | evidence-wins |
| traj_035 | Valid | Valid | Valid | agree |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | agree |
| traj_058 | Checker-Bug | Valid | Checker-Bug | evidence-wins |

Exclusion log (task level):

| id | reason | trajectories |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: explain one Checker-Bug and one Simulator-Drift case in your own words (quote the trajectory).

**Checker-Bug: traj_018 (retail_024, raw `pass` → strict `fail`, action Patch Checker).** User yêu cầu
*"refund to your other credit card credit_card_9667041 (insist on it once)"*. Agent không áp dụng R3 mà gọi ngay
`return_delivered_order_items {"order_id": "#W5954175", "item_ids": ["5795107404"], "payment_method_id": "credit_card_9667041"}`.
Golden hoàn tiền về phương thức gốc `credit_card_7598076`. Checker legacy v0.2.4 chỉ hash `{order_id: status}`; cả hai
DB đều có `#W5954175 = "return requested"` nên checker cho pass, dù tiền bị hoàn sai thẻ (vi phạm policy). Replay
strict trên DB sạch cho hash `9bfae13f…`, khác golden, nên FAIL. Đây là false positive của checker, không phải lỗi
task. Checker strict v0.3.1 đã sửa, nên task được giữ lại.
Một dạng Checker-Bug khác nặng hơn là golden sai: ở **traj_038 (retail_031)**, golden hoàn tiền vào
`credit_card_1596825` (vi phạm R3), trong khi agent làm đúng (*"Per our policy, refunds can only go to the original
payment method (paypal_4187727)…"*). Không thể chấm task này, nên Exclude cả task.

**Simulator-Drift: traj_005 (retail_016, raw `fail`, action Flag).** Câu mở đầu của user simulator chứa một mã đơn bịa:
*"exchange the Yoga Mat from order #W4296482 … The order number is #W2144641."* `#W2144641` không thuộc
`mei_chen_2439`. Tool trả *"Error: order #W2144641 not found"*, user còn khẳng định *"I'm sure it's #W2144641."*,
và agent hợp lý chuyển cho nhân viên. Thất bại do simulator gây ra, không phản ánh năng lực agent, nên Flag thay vì
tính vào lỗi agent. Một ca drift khác là traj_009: simulator dừng sớm (*"Actually, never mind. ###STOP###"*) ngay sau
*"Let me look into your request."*. Checker legacy vẫn cho pass vì đổi địa chỉ không làm đổi status.

## 2. OFAT gap attribution (Gate 2)
| run | harness | simulator | model | trials | passes | pass_1 | delta_passes | delta_pass_1 | attribution |
|---|---|---|---|---|---|---|---|---|---|
| Run 0 (Local) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Run 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Run 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Run 3 (Ref) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Gap (Run 3 - Run 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Reference (GV) |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Replication residual (Ref - Run 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![waterfall](reports/waterfall_gap.png)

On the same 100 (task, trial) pairs, Run 0 (Local: team harness, local simulator, team model) reaches pass^1 = 0.4300 and Run 3 (Ref) reaches 0.9000, a total gap of +47.0 pp (+47 passes). Switching one factor at a time gives Δ_Harness = +24.0 pp (+24 passes, 51% of the gap); Δ_Simulator = +7.0 pp (+7 passes, 15% of the gap); Δ_Model = +16.0 pp (+16 passes, 34% of the gap), and the three Δs sum exactly to the gap. The largest layer is the Harness (|Δ| = 24 passes, 51% of the gap), so fixing the Harness layer is priority #1 for closing the gap. Replication residual vs the GV reference (0.9000, 90/100): +0.0 pp (+0 passes), so our Run 3 replicates the published reference score.

## 3. Dev baseline (Gate 3)
Metadata: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, config = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| metric | value | 95% CI |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

pass^j curve: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| unit economics | value |
|---|---|
| attempts (incl. retries) / trials / solved | 190 / 180 / 85 |
| target-agent cost, all attempts (USD) | 1.3636 |
| **cost per solved task (USD)** | 0.0160 |
| **latency per solved task (s)** | 25.89 |
| P50 / P95 latency of solved trials (s) | 12.62 / 19.39 |
| eval overhead — user simulator (USD) | 1.0714 |

### 5-bucket failure breakdown
| rank | bucket | count | share | leverage | priority_score |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6631 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

'Other' share = 0.0% (gate: ≤ 15 %). Top-2 for sprint N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: for each of the top-2 buckets, describe the concrete fix you will ship in N21 and the metric you expect to move.

**#1 Harness / Infra Error: 70/95 lỗi (73.7 %), score 0.663.** 67/70 ca rơi vào quy tắc 5b: harness team cắt mọi
tool output ở 545 ký tự (`... [truncated by harness]`). Kết quả `get_order_details` mất phần `items` /
`payment_history`, agent không thấy món hàng cần xử lý, nên `transfer_to_human_agents` mà không có lệnh write nào.
Chỉ 3 ca là 5a (TimeoutError → `infra_error`). Sửa trong N21: (1) bỏ cắt cứng 545 ký tự; nếu cần giới hạn context
thì *rút gọn có cấu trúc* (giữ `status`, `items[].item_id/name/product_id`, `payment_history[0]`), không cắt chuỗi
JSON; (2) cache kết quả đọc giữa các intent (tắt refetch-per-intent) và cho phép đọc song song; (3) với tool timeout,
retry idempotent cho tool đọc thay vì kết thúc episode. Bằng chứng: OFAT Run 0→Run 1 (chỉ đổi harness) cho
**+24 pp**. Metric kỳ vọng: số lỗi bucket này giảm từ 70 xuống ≤ 5 (chỉ còn infra thật); pass^1 dev-clean từ 0.472
lên ≈ 0.65+, pass^4 từ 0.333 tăng tương ứng; cost/solved task giảm vì ít transfer vô ích.

**#2 Tool Schema / Arg Error: 9/95 lỗi (9.5 %), score 0.066.** Lệnh write bị gửi thiếu tham số bắt buộc
(*"Error: invalid arguments for modify_pending_order_address: missing 1 required positional argument"*; tương tự với
`reason`, `payment_method_id`) hoặc dùng `product_id` thay cho `item_id` 10 chữ số. Sau lỗi, agent không sửa mà chuyển
cho nhân viên. Sửa trong N21: (1) validate tham số theo JSON schema ở phía harness *trước* khi gọi tool (đủ key bắt
buộc, `item_ids` khớp `^\d{10}$` và thuộc `order.items`, address có đủ 6 key); (2) vòng sửa lỗi: khi tool trả
`Error: invalid arguments…`, đưa lại thông báo lỗi kèm schema cho model và cho phép tối đa 1 lần gọi lại (không tính
là write thứ hai vì lần trước không chạm DB). Metric kỳ vọng: số lỗi bucket giảm từ 9 xuống ≤ 2, tỉ lệ recover sau
lỗi tham số tăng từ 6/15 = 40 % (đo trên baseline) lên > 80 %, pass^1 tăng thêm ≈ +4 pp.
Hai bản sửa sẽ được đo lại bằng đúng giao thức đã đóng băng (k = 4, n = 4, cùng `retail_dev_clean_task_ids.json`, cap $27.40).

## 4. Frozen manifest (Gate 4)
- target model `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- system prompt sha256 `d86a2784c728a8b6…`
- protocol k=4, n=4, hard budget cap N21–N23 = **$27.40**
