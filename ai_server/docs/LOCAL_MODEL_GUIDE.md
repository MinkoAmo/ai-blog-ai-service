# Local Moderation Architecture (Đồ án tốt nghiệp)

## 1) Mục tiêu
- Không phụ thuộc API ngoài cho moderation.
- Dùng mô hình open-source chạy local/on-server.
- Có pipeline rõ ràng: tiền xử lý -> scoring -> rule-based hậu kiểm -> quyết định.
- Có framework đánh giá: precision/recall/F1, latency, ablation.

## 2) Pipeline triển khai
`ai_server/services/local_moderation.py`

1. Preprocessing
- Normalize text: lowercase, trim, collapse spaces.
- Tách tín hiệu regex: URL, ký tự lặp bất thường.

2. Model scoring (local)
- Sử dụng `transformers` text-classification pipeline.
- Model mặc định: `unitary/multilingual-toxic-xlm-roberta`.
- Nếu model không load được: fallback heuristic (không crash service).

3. Rule-based hậu kiểm
- Rule category:
  - `spam`: URL nhiều, cụm spam, ký tự lặp.
  - `hate`: từ khóa công kích.
  - `sexual`: từ khóa 18+.
  - `violence`: từ khóa bạo lực.

4. Decision policy
- `final_harm = max(model_harm, rules_harm)`.
- `rejected` nếu `final_harm >= local_reject_threshold` (default 0.78).
- `approved` nếu `final_harm <= local_approve_threshold` (default 0.35).
- còn lại `needs_review`.

## 3) Tích hợp vào service hiện có
Đã tích hợp local provider vào:
- `moderate_post_service.py`
- `moderate_comment_service.py`
- `moderate_thread_service.py`
- `moderate_thread_comment_service.py`

Switch runtime qua config:
- `ai_provider=local` (mặc định)
- `ai_provider=anthropic` để quay lại LLM API cũ.

## 4) Cấu hình
Trong `ai_server/config.py`:
- `ai_provider`: `local | anthropic`
- `local_moderation_model_name`: tên model local

Runtime threshold (qua config service):
- `local_reject_threshold` (default 0.78)
- `local_approve_threshold` (default 0.35)

## 5) Đánh giá mô hình
Script:
- `ai_server/evaluation/evaluate_moderation.py`
Dataset mẫu:
- `ai_server/evaluation/moderation_dataset_sample.jsonl`

Metrics:
- Accuracy
- Macro Precision / Recall / F1
- Latency: avg, p50, p95

Ablation:
- `full_pipeline` (model + rules)
- `model_only`
- `rules_only`

Run:
```bash
python -m ai_server.evaluation.evaluate_moderation \
  --dataset ai_server/evaluation/moderation_dataset_sample.jsonl \
  --output ai_server/evaluation/eval_result.json
```

## 6) Gợi ý viết báo cáo đồ án
- Trình bày kiến trúc 2 tầng (model + rule).
- Nêu rationale từng tầng và trade-off.
- Báo cáo bảng so sánh ablation để chứng minh giá trị hậu kiểm rule-based.
- Báo cáo latency p50/p95 để chứng minh khả năng chạy production.

