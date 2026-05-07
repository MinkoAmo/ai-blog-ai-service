# AI Moderation Server — API Documentation

**Base URL:** `http://localhost:8001`  
**Framework:** FastAPI  
**LLM:** Anthropic Claude (`claude-sonnet-4-6`)  
**Embedding Model:** `paraphrase-multilingual-MiniLM-L12-v2`  
**Async Queue:** Celery + Redis

---

## Mục lục

1. [GET /health](#1-get-health)
2. [POST /ai/analyze](#2-post-aianalyze)
3. [POST /ai/sentiment](#3-post-aisentiment)
4. [POST /ai/summarize](#4-post-aisummarize)
5. [POST /ai/suggest-tags](#5-post-aisuggest-tags)
6. [POST /ai/duplicate-check](#6-post-aiduplicate-check)
7. [POST /ai/moderate/post](#7-post-aimoderatepost)
8. [POST /ai/moderate/comment](#8-post-aimoderatecomment)
9. [POST /ai/pipeline/post](#9-post-aipipelinepost)
10. [GET /ai/config/{key}](#10-get-aiconfigkey)
11. [POST /ai/config](#11-post-aiconfig)
12. [POST /ai/config/reload](#12-post-aiconfigreload)
13. [POST /ai/config/validate](#13-post-aiconfigvalidate)
14. [Celery Background Tasks](#14-celery-background-tasks)
15. [Mã lỗi chung](#15-mã-lỗi-chung)
16. [Rate Limiting](#16-rate-limiting)
17. [Config Keys tham chiếu](#17-config-keys-tham-chiếu)

---

## 1. GET /health

Kiểm tra trạng thái server.

**Response `200`**

```json
{ "status": "ok" }
```

---

## 2. POST /ai/analyze

**Mục đích:** Phân tích nhanh bài viết (sentiment + summary) — **stateless**, không cần `post_id`, không ghi DB.  
Dùng bởi Spring Boot trước khi lưu bài viết. Sau khi lưu xong, backend gọi tiếp `/ai/pipeline/post` để chạy đầy đủ.

### Request

```json
{
  "title": "Tiêu đề bài viết (tuỳ chọn)",
  "content": "Nội dung bài viết..."
}
```

| Field     | Type   | Bắt buộc | Mô tả                  |
| --------- | ------ | -------- | ---------------------- |
| `title`   | string | ❌       | Tiêu đề bài viết       |
| `content` | string | ✅       | Nội dung cần phân tích |

### Response `200`

```json
{
  "sentiment": "positive",
  "sentimentScore": 0.87,
  "summary": "Bài viết trình bày...",
  "duplicateScore": 0.0
}
```

| Field            | Type                                        | Mô tả                               |
| ---------------- | ------------------------------------------- | ----------------------------------- |
| `sentiment`      | `"positive"` \| `"negative"` \| `"neutral"` | Tone cảm xúc                        |
| `sentimentScore` | float                                       | Điểm cảm xúc                        |
| `summary`        | string \| null                              | Tóm tắt (null nếu content quá ngắn) |
| `duplicateScore` | float                                       | Luôn là `0.0` ở endpoint này        |

---

## 3. POST /ai/sentiment

**Mục đích:** Phân tích cảm xúc bài viết và lưu kết quả vào DB.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết cần phân tích..."
}
```

| Field     | Type   | Bắt buộc | Mô tả                          |
| --------- | ------ | -------- | ------------------------------ |
| `post_id` | int    | ✅       | ID bài viết trong bảng `posts` |
| `content` | string | ✅       | Nội dung cần phân tích         |

### Response `200`

```json
{
  "post_id": 42,
  "tone": "positive",
  "score": 0.87,
  "keywords": ["tuyệt vời", "chất lượng", "hài lòng"],
  "skipped": false,
  "reason": null
}
```

| Field      | Type                                                | Mô tả                                    |
| ---------- | --------------------------------------------------- | ---------------------------------------- |
| `tone`     | `"positive"` \| `"negative"` \| `"neutral"` \| null | Tone cảm xúc                             |
| `score`    | float -1.0 → 1.0                                    | Điểm cảm xúc (từ LLM)                    |
| `keywords` | string[]                                            | Từ khoá thể hiện tone                    |
| `skipped`  | bool                                                | `true` nếu content quá ngắn              |
| `reason`   | string \| null                                      | `"content_too_short"` khi `skipped=true` |

### Luồng xử lý

```
1. Đọc config: sentiment_min_chars (default: 100)
2. Nếu len(content) < min_chars
     → UPSERT ai_analysis (sentiment_result=NULL)
     → Trả về { skipped: true, reason: "content_too_short" }
3. Kiểm tra rate limit → HTTP 429 nếu vượt
4. Gọi Claude API
     system: sentiment_system.txt
     user:   sentiment_user.txt (chèn content)
     Nhận JSON: { "tone", "score", "keywords" }
5. UPSERT ai_analysis.sentiment_result
6. UPDATE posts SET sentiment_score = score WHERE id = post_id
7. INSERT activity_log: action="ai_sentiment"
8. Cập nhật ai_rate_limits
```

---

## 4. POST /ai/summarize

**Mục đích:** Tự động tóm tắt nội dung bài viết.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết dài cần tóm tắt..."
}
```

### Response `200`

```json
{
  "post_id": 42,
  "summary": "Bài viết trình bày những điểm chính về...",
  "skipped": false,
  "reason": null
}
```

| Field     | Type           | Mô tả                             |
| --------- | -------------- | --------------------------------- |
| `summary` | string \| null | Đoạn tóm tắt (null nếu skipped)   |
| `skipped` | bool           | `true` nếu content quá ngắn       |
| `reason`  | string \| null | `"content_too_short"` khi skipped |

### Luồng xử lý

```
1. Đọc config: summary_min_chars (default: 300)
2. Nếu quá ngắn → UPSERT ai_analysis (auto_summary=NULL) → { skipped: true }
3. Kiểm tra rate limit
4. Gọi Claude API (max_tokens=512)
     system: summarize_system.txt
     user:   summarize_user.txt
     Nhận JSON: { "summary": "..." }
5. UPSERT ai_analysis.auto_summary
6. UPDATE posts SET summary = <summary>
7. INSERT activity_log: action="ai_summarize"
```

---

## 5. POST /ai/suggest-tags

**Mục đích:** Gợi ý tag phù hợp cho bài viết dựa trên nội dung, kèm `tag_id` từ DB.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết...",
  "title": "Tiêu đề bài viết (tuỳ chọn)"
}
```

| Field     | Type   | Bắt buộc |
| --------- | ------ | -------- |
| `post_id` | int    | ✅       |
| `content` | string | ✅       |
| `title`   | string | ❌       |

### Response `200`

```json
{
  "post_id": 42,
  "tags": [
    { "tag_id": 5, "tag_name": "python", "confidence_score": 0.95 },
    { "tag_id": null, "tag_name": "fastapi", "confidence_score": 0.88 },
    { "tag_id": 12, "tag_name": "backend", "confidence_score": 0.72 }
  ],
  "skipped": false,
  "reason": null
}
```

> `tag_id = null` nghĩa là tag chưa tồn tại trong DB.

### Luồng xử lý

```
1. Đọc config: suggest_tags_min_chars (default: 100)
2. Nếu quá ngắn → { skipped: true, reason: "content_too_short" }
3. SELECT tags (id, name) — tất cả tag hiện có trong DB
4. Kiểm tra rate limit
5. Gọi Claude API
     system: suggest_tags_system.txt
     user:   suggest_tags_user.txt (chèn title, content, existing_tags)
     Nhận JSON: { "tags": ["python", "fastapi", ...] }
6. Enrich: map tag_name → tag_id (null nếu tag chưa tồn tại)
7. UPSERT ai_analysis.suggested_tags = [{tag_id, tag_name, confidence_score}]
```

---

## 6. POST /ai/duplicate-check

**Mục đích:** Phát hiện bài viết trùng lặp bằng kỹ thuật embedding + xác nhận LLM.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết cần kiểm tra..."
}
```

### Response `200`

```json
{
  "post_id": 42,
  "is_duplicate": true,
  "matches": [
    {
      "post_id": 17,
      "cosine_score": 0.94,
      "similarity_type": "paraphrase",
      "llm_confirmed": true
    }
  ]
}
```

| `similarity_type` | Ý nghĩa                    |
| ----------------- | -------------------------- |
| `identical`       | Giống hệt nhau             |
| `paraphrase`      | Diễn đạt lại cùng nội dung |
| `related`         | Cùng chủ đề, không trùng   |
| `different`       | Không liên quan            |

### Luồng xử lý

```
1. Tính content_hash = SHA256(content)
   - Chưa có embedding → encode bằng sentence-transformers
                          INSERT ai_embeddings (vector, content_hash)
   - Đã có, hash khác  → cập nhật vector + content_hash

2. SELECT ai_embeddings JOIN posts
       WHERE posts.status != 'deleted' AND post_id != target

3. Với mỗi embedding khác:
   cosine_similarity(target_vec, other_vec)
   Nếu score > 0.5 → ứng viên tiềm năng

4. Gọi LLM xác nhận (chỉ áp dụng với score > 0.5)
     system: duplicate_confirm_system.txt
     user:   duplicate_confirm_user.txt (content_a, content_b)
     Nhận: { "is_duplicate", "similarity_type", "explanation" }

5. Nếu is_duplicate=true (identical/paraphrase):
     Đọc config: duplicate_score_threshold (default: 0.8)
     cosine_score > threshold:
       - Nếu post đang "approved" → đổi về "pending"
       - INSERT notifications cho editors

6. UPSERT ai_analysis.duplicate_matches = [...matches JSON]
7. INSERT activity_log: action="ai_duplicate_check"
```

---

## 7. POST /ai/moderate/post

**Mục đích:** Kiểm duyệt nội dung bài viết — keyword filter ưu tiên, LLM fallback.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết cần kiểm duyệt...",
  "title": "Tiêu đề (tuỳ chọn)"
}
```

### Response `200`

```json
{
  "post_id": 42,
  "result": "approved",
  "confidence": 0.96,
  "reason": "Nội dung phù hợp, không vi phạm quy định",
  "auto_applied": true
}
```

| `result`       | Ý nghĩa            |
| -------------- | ------------------ |
| `approved`     | Được duyệt         |
| `rejected`     | Từ chối            |
| `needs_review` | Cần duyệt thủ công |

| `auto_applied` | Ý nghĩa                                 |
| -------------- | --------------------------------------- |
| `true`         | Đã cập nhật `posts.status` tự động      |
| `false`        | Gửi thông báo cho editor, chờ duyệt tay |

### Luồng xử lý

```
1. Load Post từ DB → 404 nếu không tìm thấy

2. Keyword Filter (ưu tiên cao nhất)
   Đọc config: banned_keywords (list[str])
   Duyệt toàn bộ content (case-insensitive)
   Nếu khớp:
     - INSERT moderation_logs (decision="rejected", method="ai", confidence=1.0)
     - UPDATE posts SET status="rejected"
     - INSERT activity_log
     - Trả về { result: "rejected", confidence: 1.0, auto_applied: true }
     ← DỪNG, không gọi LLM

3. Kiểm tra rate limit → HTTP 429

4. Gọi Claude API
     system: moderate_post_system.txt
     user:   moderate_post_user.txt (title + content)
     Nhận: { "result", "confidence", "reason" }

5. Đọc config: confidence_threshold_auto (default: 0.9)
   auto_applied = (confidence >= threshold)

6. INSERT moderation_logs (method="ai", ai_confidence, reason)

7. Áp dụng kết quả:
   auto_applied=true  → UPDATE posts SET status = result
   auto_applied=false → INSERT notifications cho tất cả User role="editor"
                          payload: { post_id, confidence, reason }

8. INSERT activity_log: action="ai_moderation"
```

---

## 8. POST /ai/moderate/comment

**Mục đích:** Kiểm duyệt nội dung bình luận.

### Request

```json
{
  "comment_id": 99,
  "content": "Nội dung bình luận cần kiểm duyệt..."
}
```

### Response `200`

```json
{
  "comment_id": 99,
  "result": "rejected",
  "confidence": 0.98,
  "reason": "Bình luận chứa ngôn ngữ công kích cá nhân",
  "auto_applied": true
}
```

### Luồng xử lý

Tương tự [POST /ai/moderate/post](#7-post-aimoderatepost), với các điểm khác:

| Điểm khác           | Giá trị                                                     |
| ------------------- | ----------------------------------------------------------- |
| Entity              | `comments` thay vì `posts`                                  |
| Prompt files        | `moderate_comment_system.txt` / `moderate_comment_user.txt` |
| Notification type   | `"comment_review_needed"`                                   |
| Activity log action | `"ai_comment_moderation"`                                   |

---

## 9. POST /ai/pipeline/post

**Mục đích:** Kích hoạt toàn bộ pipeline AI cho một bài viết — chạy **bất đồng bộ** qua Celery.

### Request

```json
{
  "post_id": 42
}
```

### Response `200` (trả ngay, không chờ kết quả)

```json
{
  "task_id": "a3f2c1d4-5b6e-7f8a-...",
  "post_id": 42,
  "status": "queued"
}
```

### Luồng xử lý (API layer)

```
→ run_post_pipeline.delay(post_id)   (Celery task → Redis queue)
→ Trả ngay { task_id, post_id, status: "queued" }
```

### Luồng xử lý (Celery Worker)

```
1. Tạo/cập nhật ai_jobs: status="running", started_at=now

2. Load Post từ DB → fail job nếu không tìm thấy

3. Keyword Filter
   Khớp từ cấm → UPDATE posts.status="rejected", _complete_job ← DỪNG

4. asyncio.gather() — chạy SONG SONG 4 service:
   ├─ SentimentService.analyze()
   ├─ SummarizeService.summarize()
   ├─ SuggestTagsService.suggest()
   └─ DuplicateService.check()
   (lỗi từng service được ghi log, không dừng pipeline)

5. ModeratePostService.moderate()

6. _complete_job: status="done", finished_at=now, db.commit()

Lỗi RateLimitError → retry tối đa 3 lần (exponential backoff)
Lỗi khác          → ai_jobs.error_message, status="failed"
                     activity_log: action="ai_pipeline_failed"
```

---

## 10. GET /ai/config/{key}

**Mục đích:** Lấy giá trị cấu hình từ cache (hoặc DB nếu cache miss).

### Ví dụ

```
GET /ai/config/banned_keywords
```

### Response `200`

```json
{
  "key": "banned_keywords",
  "value": ["spam", "quảng cáo", "casino"]
}
```

### Luồng xử lý

```
1. Truy vấn ai_config_cache WHERE config_key = key
2. Cache hit và chưa hết hạn (expires_at > now)? → trả về value
3. Cache miss / hết hạn:
     SELECT ai_config WHERE config_key = key
     UPSERT ai_config_cache (expires_at = now + TTL)
     TTL mặc định: 60 giây (.env: config_cache_ttl)
4. 404 nếu key không tồn tại
```

---

## 11. POST /ai/config

**Mục đích:** Tạo mới hoặc cập nhật một config key.

### Request

```json
{
  "key": "confidence_threshold_auto",
  "value": 0.85
}
```

### Response `200`

```json
{
  "key": "confidence_threshold_auto",
  "value": 0.85
}
```

### Luồng xử lý

```
1. SELECT ai_config WHERE config_key = key
2. Tồn tại → UPDATE config_value
   Không   → INSERT row mới
3. db.flush()
4. config_service._refresh_key(key) → cập nhật cache ngay
```

---

## 12. POST /ai/config/reload

**Mục đích:** Xoá toàn bộ cache và đồng bộ lại từ `ai_config`.

### Response `200`

```json
{
  "status": "ok",
  "message": "Config cache reloaded"
}
```

### Luồng xử lý

```
1. DELETE ai_config_cache (tất cả rows)
2. SELECT * FROM ai_config
3. INSERT ai_config_cache cho mỗi row (expires_at = now + TTL)
```

---

## 13. POST /ai/config/validate

**Mục đích:** Dùng LLM để kiểm tra tính hợp lệ của một đoạn JSON config.

### Request

```json
{
  "config_json": "{ \"confidence_threshold_auto\": 1.5, \"banned_keywords\": \"spam\" }"
}
```

### Response `200`

```json
{
  "valid": false,
  "issues": [
    "confidence_threshold_auto phải nằm trong khoảng 0.0 – 1.0",
    "banned_keywords phải là mảng, không phải string"
  ],
  "suggestions": [
    "Đặt confidence_threshold_auto = 0.9",
    "Đổi banned_keywords thành [\"spam\"]"
  ]
}
```

### Luồng xử lý

```
1. Kiểm tra rate limit
2. Gọi Claude API
     system: config_validate_system.txt
     user:   config_json (nguyên văn)
     Nhận: { "valid", "issues": [...], "suggestions": [...] }
3. Lỗi parse → HTTP 422
```

---

## 14. Celery Background Tasks

Ngoài pipeline thủ công, hệ thống có 4 Celery task tự động:

### `poll_pending_posts` — `tasks/moderate_posts.py`

|              |                                                  |
| ------------ | ------------------------------------------------ |
| **Schedule** | Mỗi 3 phút (`post_poll_interval_seconds`)        |
| **Mục đích** | Quét posts `status='pending'` chưa được AI xử lý |

**Luồng:**

1. Lấy tối đa 50 posts `status='pending'` và `ai_attempted_at IS NULL`
2. Lấy tối đa 20 ai_jobs `status='failed'` đủ điều kiện retry (trong 5 phút, retry_count < max_retries)
3. Với mỗi post: đánh dấu `ai_attempted_at`, tạo ai_job `status='queued'`
4. Gọi `ModeratePostService.moderate()` → cập nhật job `status='done'`
5. Lỗi: ghi `job.error_message`, `status='failed'`, tăng `retry_count`

### `poll_pending_comments` — `tasks/moderate_comments.py`

Tương tự `poll_pending_posts` nhưng cho bảng `comments`.  
Schedule: Mỗi 2 phút (`comment_poll_interval_seconds`).

### `expire_old_jobs` — `tasks/cleanup.py`

Xoá các ai_jobs cũ hơn **30 ngày** có `status IN ('done', 'failed')`.

### `refresh_stale_embeddings` — `tasks/cleanup.py`

Tái tính embedding cho bài viết được sửa trong **7 ngày** qua:

1. Lấy tối đa 200 posts `status != 'deleted'` và `updated_at > 7 ngày trước`
2. Encode content bằng sentence-transformers
3. INSERT hoặc UPDATE `ai_embeddings.vector`

---

## 15. Mã lỗi chung

| HTTP Status | Trường hợp                                                      |
| ----------- | --------------------------------------------------------------- |
| `200`       | Thành công                                                      |
| `404`       | Post / comment / config key không tìm thấy                      |
| `422`       | Dữ liệu đầu vào không hợp lệ hoặc LLM trả về JSON sai định dạng |
| `429`       | Vượt giới hạn rate limit                                        |
| `500`       | Lỗi nội bộ không xác định                                       |

---

## 16. Rate Limiting

Rate limit được lưu trong bảng `ai_rate_limits` (unique: `provider + model`).

| Field              | Ý nghĩa                                |
| ------------------ | -------------------------------------- |
| `window_start`     | Thời điểm bắt đầu cửa sổ đếm           |
| `current_requests` | Số request trong cửa sổ hiện tại       |
| `current_tokens`   | Số token đã dùng trong cửa sổ hiện tại |

Khi vượt giới hạn → `RateLimitError` → HTTP 429 với thông tin `reset_at`.

---

## 17. Config Keys tham chiếu

| Key                         | Type      | Default | Mô tả                                                      |
| --------------------------- | --------- | ------- | ---------------------------------------------------------- |
| `sentiment_min_chars`       | int       | 100     | Độ dài tối thiểu để chạy sentiment                         |
| `summary_min_chars`         | int       | 300     | Độ dài tối thiểu để chạy summarize                         |
| `suggest_tags_min_chars`    | int       | 100     | Độ dài tối thiểu để gợi ý tag                              |
| `confidence_threshold_auto` | float     | 0.9     | Ngưỡng confidence để tự động áp dụng quyết định kiểm duyệt |
| `duplicate_score_threshold` | float     | 0.8     | Ngưỡng cosine score để xử lý duplicate                     |
| `banned_keywords`           | list[str] | []      | Danh sách từ bị cấm (case-insensitive)                     |
| `max_retries`               | int       | 3       | Số lần retry tối đa cho Celery tasks                       |

---

## Provider Selection for Moderation

You can choose moderation provider via environment/config:
- `ai_provider=local` -> use local model pipeline (`local_moderation.py`)
- `ai_provider=anthropic` -> use external Anthropic LLM flow

Local thresholds (read via config cache):
- `local_reject_threshold` (default 0.78)
- `local_approve_threshold` (default 0.35)
