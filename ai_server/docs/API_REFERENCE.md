# AI Moderation Server — API Reference

**Base URL:** `http://localhost:8001/ai`  
**Framework:** FastAPI · **Model:** Claude `claude-sonnet-4-6` · **Embeddings:** `paraphrase-multilingual-MiniLM-L12-v2`

---

## Mục lục

1. [POST /ai/sentiment](#1-post-aisentiment)
2. [POST /ai/summarize](#2-post-aisummarize)
3. [POST /ai/suggest-tags](#3-post-aisuggest-tags)
4. [POST /ai/duplicate-check](#4-post-aiduplicate-check)
5. [POST /ai/moderate/post](#5-post-aimoderatepost)
6. [POST /ai/moderate/comment](#6-post-aimoderatecomment)
7. [POST /ai/pipeline/post](#7-post-aipipelinepost)
8. [GET /ai/config/{key}](#8-get-aiconfigkey)
9. [POST /ai/config](#9-post-aiconfig)
10. [POST /ai/config/reload](#10-post-aiconfigreload)
11. [POST /ai/config/validate](#11-post-aiconfigvalidate)
12. [GET /health](#12-get-health)
13. [Celery Background Tasks](#13-celery-background-tasks)
14. [Mã lỗi chung](#14-mã-lỗi-chung)

---

## 1. POST /ai/sentiment

**Mô tả:** Phân tích cảm xúc (tone) của nội dung một bài viết.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết cần phân tích..."
}
```

| Field | Type | Bắt buộc | Mô tả |
|-------|------|----------|-------|
| `post_id` | int | ✅ | ID bài viết trong bảng `posts` |
| `content` | string | ✅ | Nội dung cần phân tích |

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

| Field | Type | Mô tả |
|-------|------|-------|
| `tone` | `"positive"` \| `"negative"` \| `"neutral"` \| null | Tone cảm xúc |
| `score` | float 0–1 | Độ tự tin của phân tích |
| `keywords` | string[] | Từ khoá thể hiện tone |
| `skipped` | bool | `true` nếu nội dung quá ngắn |
| `reason` | string \| null | Lý do bỏ qua (nếu `skipped=true`) |

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Đọc config: sentiment_min_chars (default: 100)
    │
    ├─ 2. Kiểm tra độ dài content
    │       content < min_chars?
    │         ├─ Có → upsert ai_analysis (sentiment_result = NULL)
    │         │       trả về {skipped: true, reason: "content_too_short"}
    │         └─ Không → tiếp tục
    │
    ├─ 3. Kiểm tra rate limit (bảng ai_rate_limits, theo provider+model)
    │       vượt quá? → RateLimitError → HTTP 429
    │
    ├─ 4. Gọi Claude API
    │       system: prompts/sentiment_system.txt
    │       user:   prompts/sentiment_user.txt (chèn content)
    │       Nhận JSON: { "tone": "...", "score": 0.x, "keywords": [...] }
    │
    ├─ 5. Parse SentimentLLMResponse
    │       Lỗi parse → ValueError → HTTP 422
    │
    ├─ 6. Cập nhật DB
    │       UPDATE posts SET sentiment_score = <score> WHERE id = post_id
    │       UPSERT ai_analysis.sentiment_result = {"tone", "score", "keywords"}
    │
    ├─ 7. Ghi activity_log: action="ai_sentiment", target_id=post_id
    │
    └─ 8. Cập nhật ai_rate_limits (current_requests +1, current_tokens +N)
           Trả về SentimentResponse
```

---

## 2. POST /ai/summarize

**Mô tả:** Tự động tóm tắt nội dung bài viết.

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

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Đọc config: summary_min_chars (default: 300)
    │
    ├─ 2. Kiểm tra độ dài
    │       quá ngắn → upsert ai_analysis (auto_summary = NULL)
    │                  trả về {skipped: true}
    │
    ├─ 3. Kiểm tra rate limit → HTTP 429 nếu vượt
    │
    ├─ 4. Gọi Claude API (max_tokens=512)
    │       system: prompts/summarize_system.txt
    │       user:   prompts/summarize_user.txt
    │       Nhận JSON: { "summary": "..." }
    │
    ├─ 5. Cập nhật DB đồng thời
    │       UPSERT ai_analysis.auto_summary = <summary>
    │       UPDATE posts SET summary = <summary> WHERE id = post_id
    │
    ├─ 6. Ghi activity_log: action="ai_summarize"
    │
    └─ 7. Trả về SummarizeResponse
```

---

## 3. POST /ai/suggest-tags

**Mô tả:** Gợi ý tag phù hợp cho bài viết, kèm tag_id từ DB.

### Request

```json
{
  "post_id": 42,
  "content": "Nội dung bài viết...",
  "title": "Tiêu đề bài viết (tuỳ chọn)"
}
```

### Response `200`

```json
{
  "post_id": 42,
  "tags": [
    { "tag_id": 5,   "tag_name": "python",   "confidence_score": 0.95 },
    { "tag_id": null,"tag_name": "fastapi",  "confidence_score": 0.88 },
    { "tag_id": 12,  "tag_name": "backend",  "confidence_score": 0.72 }
  ],
  "skipped": false,
  "reason": null
}
```

> `tag_id = null` nghĩa là tag chưa tồn tại trong DB.

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Đọc config: suggest_tags_min_chars (default: 100)
    │
    ├─ 2. Kiểm tra độ dài → {skipped: true} nếu quá ngắn
    │
    ├─ 3. Truy vấn bảng tags → lấy toàn bộ {id, name} hiện có
    │
    ├─ 4. Kiểm tra rate limit
    │
    ├─ 5. Gọi Claude API
    │       system: prompts/suggest_tags_system.txt
    │       user:   prompts/suggest_tags_user.txt
    │                 (chèn title, content, danh sách tag hiện có)
    │       Nhận JSON: { "tags": ["python", "fastapi", ...] }
    │
    ├─ 6. Enrich tags
    │       Với mỗi tag_name → tra name_to_id map → gán tag_id (hoặc null)
    │       Tạo list: [{tag_id, tag_name, confidence_score}, ...]
    │
    ├─ 7. UPSERT ai_analysis.suggested_tags = <enriched_list> (JSON)
    │
    └─ 8. Trả về SuggestTagsResponse
```

---

## 4. POST /ai/duplicate-check

**Mô tả:** Phát hiện bài viết trùng lặp bằng embedding + xác nhận LLM.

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

| `similarity_type` | Ý nghĩa |
|---|---|
| `identical` | Giống hệt nhau |
| `paraphrase` | Diễn đạt lại cùng nội dung |
| `related` | Cùng chủ đề, không trùng |
| `different` | Không liên quan |

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Đảm bảo embedding của post_id tồn tại
    │       Tính content_hash = SHA256(content)
    │       Nếu chưa có → encode bằng sentence-transformers
    │                     INSERT ai_embeddings (vector, content_hash)
    │       Nếu đã có nhưng hash khác → cập nhật vector + content_hash
    │
    ├─ 2. Truy vấn tất cả ai_embeddings của bài viết khác
    │       JOIN posts WHERE posts.status != 'deleted'
    │             AND ai_embeddings.post_id != post_id
    │
    ├─ 3. Tính cosine similarity
    │       cosine_similarity(target_vec, other_vec) cho từng bài
    │       Nếu score > 0.5 → ứng viên tiềm năng
    │
    ├─ 4. Xác nhận LLM (chỉ áp dụng với ứng viên score > 0.5)
    │       system: prompts/duplicate_confirm_system.txt
    │       user:   prompts/duplicate_confirm_user.txt
    │                 (chèn content_a, content_b)
    │       Nhận: { "is_duplicate": true, "similarity_type": "paraphrase", ... }
    │
    ├─ 5. Xử lý nếu là duplicate được xác nhận
    │       Đọc config: duplicate_score_threshold (default: 0.8)
    │       cosine_score > threshold:
    │         - post đang ở "approved" → đổi về "pending"
    │         - INSERT notification cho từng editor:
    │             payload: { post_id, duplicate_of_id, score }
    │
    ├─ 6. Lưu kết quả
    │       UPSERT ai_analysis.duplicate_matches = [...matches JSON...]
    │       INSERT activity_log: action="ai_duplicate_check"
    │
    └─ 7. Trả về DuplicateCheckResponse
```

---

## 5. POST /ai/moderate/post

**Mô tả:** Kiểm duyệt nội dung bài viết (keyword filter → LLM).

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

| `result` | Ý nghĩa |
|---|---|
| `approved` | Được duyệt |
| `rejected` | Từ chối |
| `needs_review` | Cần duyệt thủ công (LLM không chắc) |

| `auto_applied` | Ý nghĩa |
|---|---|
| `true` | Đã cập nhật posts.status tự động |
| `false` | Gửi thông báo cho editor, chờ duyệt tay |

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Load bài viết từ DB (404 nếu không tìm thấy)
    │
    ├─ 2. Keyword Filter (ưu tiên cao nhất)
    │       Đọc config: banned_keywords (list[str])
    │       Tìm từ bị cấm trong content (case-insensitive)
    │       Nếu khớp:
    │         - INSERT moderation_logs (content_type="post", content_id, result="rejected")
    │         - UPDATE posts SET status="rejected"
    │         - Ghi activity_log
    │         - Trả về {result: "rejected", confidence: 1.0, auto_applied: true}
    │         ← DỪNG, không gọi LLM
    │
    ├─ 3. Kiểm tra rate limit
    │
    ├─ 4. Gọi Claude API
    │       system: prompts/moderate_post_system.txt
    │       user:   prompts/moderate_post_user.txt (title + content)
    │       Nhận: { "result": "approved|rejected|needs_review",
    │               "confidence": 0.x, "reason": "..." }
    │
    ├─ 5. Đọc config: confidence_threshold_auto (default: 0.9)
    │       auto_applied = (confidence >= threshold)
    │
    ├─ 6. INSERT moderation_logs
    │         (content_type="post", content_id, result, method="ai", ai_confidence, reason)
    │
    ├─ 7. Áp dụng kết quả
    │       auto_applied = true:
    │         UPDATE posts SET status = result
    │       auto_applied = false (confidence < threshold):
    │         INSERT notifications cho tất cả User có role="editor":
    │           payload: { post_id, confidence, reason }
    │
    ├─ 8. Ghi activity_log: action="ai_moderation"
    │
    └─ 9. Trả về ModeratePostResponse
```

---

## 6. POST /ai/moderate/comment

**Mô tả:** Kiểm duyệt nội dung bình luận.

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

### Chi tiết xử lý

> Luồng xử lý tương tự [POST /ai/moderate/post](#5-post-aimoderatepost) với các điểm khác:

| Điểm khác | Comment |
|---|---|
| Entity | `comments` thay vì `posts` |
| moderation_logs | `content_type = "comment"` |
| Prompt | `moderate_comment_system.txt` / `moderate_comment_user.txt` |
| Notification | `type = "comment_review_needed"`, payload: `{ comment_id, confidence, reason }` |
| activity_log | `action = "ai_comment_moderation"` |

---

## 7. POST /ai/pipeline/post

**Mô tả:** Kích hoạt toàn bộ pipeline xử lý AI cho một bài viết — chạy **bất đồng bộ** qua Celery.

### Request

```json
{
  "post_id": 42
}
```

### Response `200`

```json
{
  "task_id": "a3f2c1d4-...",
  "post_id": 42,
  "status": "queued"
}
```

### Chi tiết xử lý (API layer)

```
Request vào
    │
    ├─ Gọi run_post_pipeline.delay(post_id)   ← Celery task
    │       Task được đẩy vào Redis queue
    │
    └─ Trả ngay: { task_id, post_id, status: "queued" }
               (không chờ kết quả)
```

### Chi tiết xử lý (Celery Worker — task: `post_pipeline`)

```
Celery nhận task
    │
    ├─ 1. Tạo/cập nhật ai_jobs: status="running", started_at=now
    │
    ├─ 2. Load Post từ DB (nếu không có → fail job)
    │
    ├─ 3. Keyword Filter
    │       Khớp từ cấm → UPDATE posts.status="rejected"
    │                       _complete_job (status="done")  ← DỪNG
    │
    ├─ 4. asyncio.gather() — chạy song song 4 service:
    │       ├─ SentimentService.analyze()
    │       ├─ SummarizeService.summarize()
    │       ├─ SuggestTagsService.suggest()
    │       └─ DuplicateService.check()
    │             (lỗi từng service được ghi log, không dừng pipeline)
    │
    ├─ 5. ModeratePostService.moderate()
    │
    ├─ 6. _complete_job: status="done", finished_at=now
    │       db.commit()
    │
    └─ Nếu RateLimitError → retry với exponential backoff (tối đa 3 lần)
       Nếu Exception khác  → ghi ai_jobs.error_message, status="failed"
                             ghi activity_log: action="ai_pipeline_failed"
```

---

## 8. GET /ai/config/{key}

**Mô tả:** Lấy giá trị cấu hình từ cache (hoặc DB nếu cache miss).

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

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Truy vấn ai_config_cache WHERE config_key = key
    │
    ├─ 2. Tìm thấy và chưa hết hạn (expires_at > now)?
    │       Có → parse JSON value → trả về
    │       Không → tiếp tục
    │
    ├─ 3. Cache miss / hết hạn
    │       Truy vấn ai_config WHERE config_key = key
    │       UPSERT ai_config_cache (config_value, expires_at = now + TTL)
    │       TTL mặc định: 60 giây (cấu hình qua .env: config_cache_ttl)
    │
    └─ 4. Trả về value (parse JSON nếu hợp lệ, giữ nguyên string nếu không)
           404 nếu key không tồn tại
```

---

## 9. POST /ai/config

**Mô tả:** Tạo mới hoặc cập nhật một key trong `ai_config` và làm mới cache.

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

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. SELECT ai_config WHERE config_key = key
    │
    ├─ 2. Tồn tại? → UPDATE config_value
    │     Không?   → INSERT row mới
    │
    ├─ 3. db.flush()
    │
    ├─ 4. config_service._refresh_key(key)
    │       → cập nhật ai_config_cache với giá trị mới
    │
    └─ 5. Trả về ConfigGetResponse
```

---

## 10. POST /ai/config/reload

**Mô tả:** Xoá toàn bộ cache và đồng bộ lại từ `ai_config`.

### Response `200`

```json
{
  "status": "ok",
  "message": "Config cache reloaded"
}
```

### Chi tiết xử lý

```
Request vào
    │
    ├─ DELETE ai_config_cache (tất cả rows)
    │
    ├─ SELECT * FROM ai_config
    │
    ├─ INSERT ai_config_cache cho mỗi row
    │       expires_at = now + TTL
    │
    └─ Trả về { status: "ok" }
```

---

## 11. POST /ai/config/validate

**Mô tả:** Dùng LLM để kiểm tra tính hợp lệ của một đoạn JSON config.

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

### Chi tiết xử lý

```
Request vào
    │
    ├─ 1. Kiểm tra rate limit
    │
    ├─ 2. Gọi Claude API
    │       system: prompts/config_validate_system.txt
    │       user:   config_json (nguyên văn)
    │       Nhận: { "valid": bool, "issues": [...], "suggestions": [...] }
    │
    └─ 3. Trả về ConfigValidateResponse
           Lỗi parse → HTTP 422
```

---

## 12. GET /health

**Mô tả:** Kiểm tra trạng thái server.

### Response `200`

```json
{ "status": "ok" }
```

---

## 13. Celery Background Tasks

Ngoài pipeline thủ công, hệ thống có 4 Celery task tự động:

### `poll_pending_posts` — `tasks/moderate_posts.py`

| Thuộc tính | Giá trị |
|---|---|
| Schedule | Mỗi 3 phút (cấu hình `post_poll_interval_seconds`) |
| Mục đích | Quét posts có `status='pending'` chưa được AI xử lý |

**Luồng:**
1. Lấy tối đa 50 posts `status='pending'` và `ai_attempted_at IS NULL`
2. Lấy tối đa 20 ai_jobs `status='failed'` đủ điều kiện retry
3. Với mỗi post: đánh dấu `ai_attempted_at`, tạo ai_job `status='queued'`
4. Gọi `ModeratePostService.moderate()` → cập nhật job `status='done'`
5. Lỗi: ghi `job.error_message`, `status='failed'`, tăng `retry_count`

### `poll_pending_comments` — `tasks/moderate_comments.py`

Tương tự `poll_pending_posts` nhưng cho bảng `comments`.

### `expire_old_jobs` — `tasks/cleanup.py`

Xoá các ai_jobs cũ hơn 30 ngày có `status IN ('done', 'failed')`.

### `refresh_stale_embeddings` — `tasks/cleanup.py`

Tái tính embedding cho các bài viết được sửa trong 7 ngày qua:
1. Lấy tối đa 200 posts `status != 'deleted'` và `updated_at > 7 ngày trước`
2. Encode content bằng sentence-transformers
3. INSERT hoặc UPDATE `ai_embeddings.vector`

---

## 14. Mã lỗi chung

| HTTP Status | Trường hợp |
|---|---|
| `200` | Thành công |
| `404` | Post/comment/config key không tìm thấy |
| `422` | Dữ liệu đầu vào không hợp lệ hoặc LLM trả về JSON sai định dạng |
| `429` | Vượt giới hạn rate limit (`ai_rate_limits`, theo provider + model) |
| `500` | Lỗi nội bộ không xác định |

### Rate Limit

Rate limit được lưu trong bảng `ai_rate_limits` (unique key: `provider + model`):

- `requests_per_minute` — số request tối đa mỗi phút
- `tokens_per_minute` — số token tối đa mỗi phút
- Cửa sổ 60 giây tự reset khi `now >= window_start + 60s`
- Vượt ngưỡng → `RateLimitError` → HTTP 429 kèm thời điểm reset

---

## Cấu hình AI (bảng `ai_config`)

| Key | Default | Mô tả |
|---|---|---|
| `banned_keywords` | `[]` | Danh sách từ cấm (keyword filter) |
| `sentiment_min_chars` | `100` | Độ dài tối thiểu để phân tích tone |
| `summary_min_chars` | `300` | Độ dài tối thiểu để tóm tắt |
| `suggest_tags_min_chars` | `100` | Độ dài tối thiểu để gợi ý tag |
| `confidence_threshold_auto` | `0.9` | Ngưỡng tự động áp dụng kết quả kiểm duyệt |
| `duplicate_score_threshold` | `0.8` | Ngưỡng cosine để kết luận duplicate |
| `max_retries` | `3` | Số lần retry tối đa cho Celery tasks |
