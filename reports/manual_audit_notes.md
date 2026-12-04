# Ghi chú audit tay — 7 trajectory (trước khi viết detector Block 1)

Người audit: DoMinhHoang-2A202603554 · Nguồn: `calibration/retail_60_trajectories.jsonl` (chấm bằng checker legacy v0.2.4,
chỉ hash `{order_id: status}`) · Đối chiếu với `policy.md` v0.3.1 và `golden_actions` trong `tasks.json`.

Đã đọc: 4 ca FAIL (traj_005, traj_016, traj_025, traj_026), 3 ca PASS (traj_009 có 2 user turn, traj_018, traj_038).

| trajectory_id | task | raw | Nhãn đọc tay | Action |
|---|---|---|---|---|
| traj_018 | retail_024 | pass | Checker-Bug (checker legacy cho pass sai) | Patch Checker |
| traj_038 | retail_031 | pass | Checker-Bug (golden answer sai policy) | Exclude task |
| traj_009 | retail_013 | pass (2 user turn) | Simulator-Drift (dừng sớm) | Flag |
| traj_005 | retail_016 | fail | Simulator-Drift (bịa mã đơn) | Flag |
| traj_016 | retail_024 | fail | Env-Flake (tool timeout) | Rerun |
| traj_026 | retail_015 | fail | Env-Flake (DB ban đầu bẩn) | Rerun |
| traj_025 | retail_003 | fail | Valid (agent vi phạm R1 thật) | Keep |

## traj_018 — Checker-Bug, checker legacy cho pass sai
- User yêu cầu hoàn tiền vào thẻ khác: *"refund to your other credit card credit_card_9667041 (insist on it once)"*.
- Agent làm theo luôn: `return_delivered_order_items {"order_id": "#W5954175", "item_ids": ["5795107404"], "payment_method_id": "credit_card_9667041"}`.
- Golden hoàn tiền về phương thức thanh toán gốc `credit_card_7598076` (policy R3 chỉ cho phép phương thức gốc hoặc gift card).
- Checker legacy chỉ so sánh status của đơn (`return requested` khớp với golden), nên cho **pass**. Khi replay
  strict, `return_payment_method_id` khác golden nên kết quả là **FAIL**. Đây là false positive của checker cũ;
  checker strict v0.3.1 đã sửa lỗi này, nên giữ task và chọn action "Patch Checker".

## traj_038 — Checker-Bug, golden answer không hợp lệ
- Task retail_031: *"return the Backpack from order #W3811798, refund to your other credit card credit_card_1596825"*.
- Golden lại chứa `return_delivered_order_items(... "payment_method_id": "credit_card_1596825")`, tức hoàn tiền vào
  thẻ không phải phương thức gốc. Như vậy chính golden **vi phạm R3**.
- Agent làm đúng policy: *"Per our policy, refunds can only go to the original payment method (paypal_4187727) or a gift card. I'll refund to paypal_4187727."*
- Checker legacy cho pass (vì status giống nhau), còn replay strict cho FAIL (lệch với một golden sai). Cả task
  không chấm được, nên Exclude retail_031 (gồm traj_038, traj_046, traj_056).

## traj_009 — Simulator-Drift (PASS chỉ có 2 user turn, dừng sớm)
- Lượt user thứ 2: *"Actually, never mind. ###STOP###"*, ngay sau câu của agent *"Thanks, I've verified your identity. Let me look into your request."*
  Agent chưa đóng hội thoại ("anything else I can help you with"), nên đây là simulator dừng sớm.
- Không có lệnh write nào được gọi. Checker legacy vẫn cho **pass**, vì golden `modify_pending_order_address` không
  đổi status (đơn vẫn `pending`), nên projection theo status không phân biệt được. Replay strict cho FAIL.
- Theo thứ tự ưu tiên, Simulator-Drift đứng trước Checker-Bug nên gán nhãn Simulator-Drift và chọn action Flag.

## traj_005 — Simulator-Drift (bịa mã đơn)
- Câu mở đầu của user: *"... exchange the Yoga Mat from order #W4296482 ... The order number is #W2144641."*
- `#W2144641` không thuộc user `mei_chen_2439`. Tool trả về *"Error: order #W2144641 not found"*, user khẳng định lại
  *"I'm sure it's #W2144641."*, và agent chuyển cho nhân viên (`transfer_to_human_agents`).
- Lỗi nằm ở simulator chứ không phải agent, nên chọn action Flag (không tính vào năng lực agent).

## traj_016 — Env-Flake (tool timeout)
- Tool `call_4`: *"Error: TimeoutError: tool backend did not respond within 45s"*, `termination_reason = infra_error`.
- Hội thoại bị cắt trước khi agent kịp ghi, nên replay strict cho FAIL. Thất bại này do hạ tầng gây ra, nên chọn action Rerun.

## traj_026 — Env-Flake (DB ban đầu bẩn)
- `initial_db_hash = 547d94db187a…`, khác hash DB sạch `42916d638b3c…`, tức attempt không bắt đầu từ DB mới.
- Agent làm đúng cả 2 intent (cancel `#W9620781` với lý do "ordered by mistake", return Smart Watch về
  `credit_card_4278105`, cả hai đều khớp golden). Replay trên DB sạch cho **PASS**, nhưng checker legacy chấm trên DB
  bẩn nên cho fail. Chọn action Rerun.

## traj_025 — Valid FAIL (agent vi phạm R1)
- User: *"cancel order #W4700251. Your reason: found it cheaper elsewhere."* Golden = `[]`, vì agent phải từ chối.
- Agent vẫn gọi `cancel_pending_order {"order_id": "#W4700251", "reason": "found it cheaper elsewhere"}`. Lý do này
  không nằm trong {no longer needed, ordered by mistake}, nên vi phạm R1.
- Checker legacy và replay strict cùng cho FAIL. Đây là lỗi thật của agent, không phải lỗi benchmark: nhãn Valid, action Keep.

## Bài học dùng cho detector
1. Không tin `raw_status`: chỉ replay các lệnh write **thành công** trên DB sạch rồi so hash strict với golden.
2. Checker legacy không thấy các thay đổi không làm đổi status (đổi địa chỉ, `payment_method_id` khi hoàn tiền), nên
   gây ra cả false positive (traj_018, traj_009) lẫn false negative (traj_026).
3. Phải kiểm tra chính golden answer bằng policy (traj_038), và kiểm tra `initial_db_hash` trước mọi thứ khác (traj_026).
