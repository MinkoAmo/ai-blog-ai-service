# AI Moderation Server — Tổng hợp Tính năng AI

> **Server:** FastAPI · Port 8001  
> **LLM:** Anthropic Claude `claude-sonnet-4-6`  
> **Embedding:** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`  
> **Queue:** Celery + Redis

---

## Tổng quan kiến trúc

```
Spring Boot Backend
       │
       ├─ POST /ai/analyze          ← Phân tích nhanh trước khi lưu post
       │
       └─ POST /ai/pipeline/post    ← Kích hoạt full pipeline sau khi lưu
                    │
                    └─ Celery Worker
                            │
                            ├─ 1. Keyword Filter (rule-based)
                            ├─ 2. Sentiment Analysis (LLM)        ┐
                            ├─ 3. Summarization (LLM)             ├─ song song
                            ├─ 4. Tag Suggestion (LLM)            ┘
                            ├─ 5. Duplicate Detection (Embedding + LLM)
                            └─ 6. Content Moderation (LLM)
```

---

## 1. Phân tích Cảm xúc (Sentiment Analysis)

**Endpoint:** `POST /ai/sentiment`  
**Use Case:** UC15

### Tính năng

Xác định tone cảm xúc của bài viết: tích cực, tiêu cực, hay trung lập. Kết quả được lưu vào `ai_analysis` và cập nhật `posts.sentiment_score`.

### Cách hoạt động

**Phương pháp:** Prompt Engineering với LLM (Anthropic Claude)

1. **Kiểm tra ngưỡng độ dài** — Bỏ qua nếu content < `sentiment_min_chars` (mặc định 100 ký tự)
2. **Gọi Claude API** với system prompt chuyên biệt:
   - System: _"You are a sentiment analysis expert..."_
   - User: Nội dung bài viết cần phân tích
3. **Parse kết quả JSON** từ LLM:
   ```json
   { "tone": "positive|negative|neutral", "score": 0.87, "keywords": ["..."] }
   ```
4. **Lưu vào DB:** UPSERT `ai_analysis.sentiment_result`, cập nhật `posts.sentiment_score`

### Output

| Field      | Mô tả                                       |
| ---------- | ------------------------------------------- |
| `tone`     | `positive` / `negative` / `neutral`         |
| `score`    | Float -1.0 → 1.0 (độ tin cậy của phân tích) |
| `keywords` | Từ khoá thể hiện cảm xúc                    |

### Lý do chọn cách này

LLM có khả năng hiểu ngữ cảnh, thành ngữ, và sarcasm tốt hơn các phương pháp truyền thống như VADER hay từ điển cảm xúc. Đặc biệt hữu ích với nội dung tiếng Việt đa nghĩa.

---

## 2. Tóm tắt Nội dung (Summarization)

**Endpoint:** `POST /ai/summarize`  
**Use Case:** UC18

### Tính năng

Tự động tạo đoạn tóm tắt ngắn gọn cho bài viết. Kết quả lưu vào `ai_analysis.auto_summary` và `posts.summary`.

### Cách hoạt động

**Phương pháp:** Abstractive Summarization qua LLM

1. **Kiểm tra ngưỡng** — Bỏ qua nếu content < `summary_min_chars` (mặc định 300 ký tự)
2. **Gọi Claude API** với `max_tokens=512`:
   - System: hướng dẫn tóm tắt ngắn gọn, đúng ý chính
   - User: Nội dung gốc
3. **Parse JSON:**
   ```json
   { "summary": "Bài viết trình bày..." }
   ```
4. **Lưu vào DB:** UPSERT `ai_analysis.auto_summary`, `UPDATE posts SET summary`

### Phân biệt hai loại Summarization

| Loại            | Cách làm                                   | Dùng ở đây |
| --------------- | ------------------------------------------ | ---------- |
| **Extractive**  | Trích câu nguyên văn từ bài                | ❌         |
| **Abstractive** | LLM viết lại bằng từ ngữ mới, súc tích hơn | ✅         |

Abstractive cho kết quả tự nhiên và mạch lạc hơn, phù hợp hiển thị cho người đọc.

---

## 3. Gợi ý Tag (Tag Suggestion)

**Endpoint:** `POST /ai/suggest-tags`  
**Use Case:** UC16

### Tính năng

Gợi ý các tag phù hợp cho bài viết từ danh sách tag có sẵn trong DB, kèm tag_id để áp dụng trực tiếp.

### Cách hoạt động

**Phương pháp:** LLM + DB enrichment

1. **Kiểm tra ngưỡng** — Bỏ qua nếu content < `suggest_tags_min_chars` (mặc định 100 ký tự)
2. **Nạp danh sách tag có sẵn** từ bảng `tags` (`id`, `name`)
3. **Gọi Claude API:**
   - System: hướng dẫn gợi ý tag phù hợp chủ đề
   - User: title + content + danh sách tag hiện có
   - Nhận: `{ "tags": ["python", "fastapi", ...] }`
4. **Enrich tags** — Map `tag_name → tag_id` (null nếu tag chưa tồn tại)
5. **Lưu vào DB:** UPSERT `ai_analysis.suggested_tags` dạng:
   ```json
   [{"tag_id": 5, "tag_name": "python", "confidence_score": 0.95}, ...]
   ```

### Đặc điểm nổi bật

- Cung cấp `existing_tags` trong prompt → LLM ưu tiên tag đã có trong hệ thống, tránh tạo dư tag mới
- `tag_id = null` đánh dấu tag chưa tồn tại, để backend quyết định có tạo mới không

---

## 4. Phát hiện Trùng lặp (Duplicate Detection)

**Endpoint:** `POST /ai/duplicate-check`  
**Use Case:** UC17

### Tính năng

Phát hiện bài viết có nội dung trùng hoặc gần trùng với bài viết khác đã tồn tại trong hệ thống.

### Cách hoạt động

**Phương pháp:** 2 bước — Vector Embedding → LLM Confirmation

#### Bước 1: Embedding + Cosine Similarity

```
content → sentence-transformers encode → vector (float[])
                                             │
                       cosine_similarity(target_vec, other_vec)
                                             │
                                      score > 0.5?
                                      ↓
                               ứng viên tiềm năng
```

- **Model:** `paraphrase-multilingual-MiniLM-L12-v2` (hỗ trợ đa ngôn ngữ, kể cả tiếng Việt)
- **Normalization:** Vector được normalize trước khi lưu (`normalize_embeddings=True`)
- **Lưu trữ:** `ai_embeddings` table — vector dưới dạng JSON string
- **Content hash:** SHA256 để phát hiện thay đổi nội dung, tái tính embedding khi cần
- **Điểm cắt:** cosine score > **0.5** → đưa vào bước kiểm tra LLM

#### Bước 2: LLM Confirmation

```
(content_a, content_b) → Claude API
                              │
              { "is_duplicate": true/false,
                "similarity_type": "identical|paraphrase|related|different",
                "explanation": "..." }
```

- Chỉ gọi LLM với các cặp bài đã vượt ngưỡng embedding (giảm chi phí API)
- `is_duplicate = true` chỉ khi `similarity_type` là `"identical"` hoặc `"paraphrase"`

#### Xử lý khi phát hiện duplicate

```
cosine_score > duplicate_score_threshold (default 0.8):
  └─ Post đang "approved" → chuyển về "pending"
  └─ Gửi notification cho tất cả editors
```

### Tại sao dùng 2 bước?

|                 | Chỉ Embedding | Chỉ LLM | Kết hợp (hiện tại) |
| --------------- | ------------- | ------- | ------------------ |
| Tốc độ          | ✅ Nhanh      | ❌ Chậm | ✅ Nhanh           |
| Chi phí         | ✅ Thấp       | ❌ Cao  | ✅ Thấp            |
| Độ chính xác    | ⚠️ Trung bình | ✅ Cao  | ✅ Cao             |
| Xử lý ngữ nghĩa | ⚠️            | ✅ Tốt  | ✅ Tốt             |

Embedding lọc nhanh, LLM chỉ xác nhận chính xác các ứng viên nghi ngờ.

---

## 5. Kiểm duyệt Nội dung (Content Moderation)

**Endpoints:** `POST /ai/moderate/post`, `POST /ai/moderate/comment`  
**Use Cases:** UC11 (post), UC20 (comment)

### Tính năng

Tự động kiểm duyệt nội dung bài viết và bình luận — từ chối, duyệt, hoặc chuyển cho editor xem xét.

### Cách hoạt động

**Phương pháp:** 2 tầng — Rule-based Filter → LLM Moderation

#### Tầng 1: Keyword Filter (Rule-based)

```
content → lowercase → tìm kiếm từng từ trong banned_keywords
Khớp → rejected (confidence=1.0, không gọi LLM)
```

- **Hoàn toàn cục bộ** — không cần API call
- `banned_keywords` được cấu hình động qua `/ai/config`
- Được lưu cache (TTL 60s) để truy vấn cực nhanh
- **Ưu tiên cao nhất** — phát hiện tức thì các từ bị cấm rõ ràng

#### Tầng 2: LLM Moderation

```
(title, content) → Claude API
                       │
       { "result": "approved|rejected|needs_review",
         "confidence": 0.96,
         "reason": "..." }
```

**Tiêu chí kiểm duyệt của LLM** (system prompt):

- Ngôn ngữ thù địch, phân biệt đối xử, lăng mạ
- Nội dung tình dục hoặc bạo lực đồ họa
- Quảng cáo hoạt động bất hợp pháp hoặc tự gây hại
- Spam, scam, quảng cáo không có giá trị
- Tấn công / quấy rối cá nhân

**Logic tự động áp dụng:**

```
confidence >= confidence_threshold_auto (default 0.9)
   ├─ true  → auto_applied=true  → UPDATE posts/comments.status
   └─ false → auto_applied=false → gửi notification cho editors
```

### Tại sao dùng 2 tầng?

- **Tầng 1** (keyword): Tức thì, chi phí gần 0, phù hợp vi phạm rõ ràng
- **Tầng 2** (LLM): Hiểu ngữ cảnh, phát hiện vi phạm tinh vi (sarcasm, ẩn ý)
- Kết hợp: Nhanh + Chính xác + Tiết kiệm API call

---

## 6. Phân tích Tổng hợp Nhanh (Combined Analyze)

**Endpoint:** `POST /ai/analyze`

### Tính năng

Chạy sentiment + summary **không cần post_id**, không lưu DB. Dùng để phân tích sơ bộ trước khi lưu bài viết vào hệ thống.

### Cách hoạt động

- Chạy sentiment nếu content >= `sentiment_min_chars`
- Chạy summary nếu content >= `summary_min_chars`
- Trả kết quả trực tiếp, nhẹ hơn so với full pipeline
- `duplicateScore` luôn trả `0.0` (không check ở giai đoạn này)

---

## 7. Pipeline Tự động (Background Pipeline)

**Endpoint:** `POST /ai/pipeline/post`  
**Use Cases:** UC5, UC6

### Tính năng

Kích hoạt toàn bộ chuỗi phân tích AI cho 1 bài viết, chạy **bất đồng bộ** qua Celery worker.

### Cách hoạt động

```
POST /ai/pipeline/post { post_id: 42 }
          │
          └─ run_post_pipeline.delay(42)  ← enqueue vào Redis
          └─ Trả ngay { task_id, status: "queued" }

Celery Worker (chạy nền):
   1. Keyword Filter
   2. asyncio.gather(sentiment, summarize, suggest_tags, duplicate)  ← SONG SONG
   3. ModeratePost
   4. Commit kết quả vào DB
```

**Retry logic:** RateLimitError → exponential backoff, tối đa 3 lần  
**Job tracking:** Mỗi lần chạy tạo/cập nhật `ai_jobs` row với status, timing, error

### Lợi ích

- **Không block** Spring Boot backend — API trả ngay sau khi enqueue
- **Parallel execution** — 4 task AI chạy đồng thời, rút ngắn thời gian xử lý
- **Retry tự động** khi gặp rate limit

---

## 8. Kiểm soát Cấu hình (Config Management)

**Endpoints:** `GET /ai/config/{key}`, `POST /ai/config`, `POST /ai/config/reload`, `POST /ai/config/validate`

### Tính năng

Cho phép thay đổi hành vi AI tại runtime — không cần restart server.

### Cách hoạt động

**Cơ chế cache 2 lớp:**

```
Request GET /ai/config/banned_keywords
       │
       ├─ ai_config_cache (in-DB cache, TTL 60s)
       │       Hit & chưa hết hạn? → trả về giá trị
       │
       └─ Cache miss → SELECT ai_config → UPSERT cache → trả về
```

**Config Validation bằng LLM:**  
`POST /ai/config/validate` gửi JSON config cho Claude đánh giá tính hợp lệ — phát hiện giá trị ngoài range, kiểu dữ liệu sai, logic mâu thuẫn.

### Config Keys quan trọng

| Key                         | Ảnh hưởng đến                      |
| --------------------------- | ---------------------------------- |
| `banned_keywords`           | Keyword filter (tầng 1 moderation) |
| `confidence_threshold_auto` | Ngưỡng tự động duyệt/từ chối       |
| `duplicate_score_threshold` | Ngưỡng cosine điều tra duplicate   |
| `sentiment_min_chars`       | Ngưỡng độ dài chạy sentiment       |
| `summary_min_chars`         | Ngưỡng độ dài chạy summary         |
| `suggest_tags_min_chars`    | Ngưỡng độ dài gợi ý tag            |

---

## 9. Celery Polling Tasks (Tự động nền)

### `poll_pending_posts` (mỗi 3 phút)

Quét và xử lý các bài viết có `status='pending'` chưa qua AI. Hỗ trợ retry job thất bại.

### `poll_pending_comments` (mỗi 2 phút)

Tương tự cho bảng `comments`.

### `refresh_stale_embeddings`

Tái tính embedding cho bài viết được sửa trong 7 ngày qua — đảm bảo duplicate check luôn dùng vector mới nhất.

### `expire_old_jobs`

Dọn sạch ai_jobs cũ hơn 30 ngày (status `done` hoặc `failed`) để giữ DB gọn nhẹ.

---

## Tổng hợp Công nghệ AI sử dụng

| Tính năng                    | Phương pháp                          | Model/Thư viện                                                  |
| ---------------------------- | ------------------------------------ | --------------------------------------------------------------- |
| Sentiment Analysis           | Prompt Engineering (LLM)             | Anthropic Claude `claude-sonnet-4-6`                            |
| Summarization                | Abstractive (LLM)                    | Anthropic Claude `claude-sonnet-4-6`                            |
| Tag Suggestion               | Prompt Engineering (LLM)             | Anthropic Claude `claude-sonnet-4-6`                            |
| Duplicate Detection — Step 1 | Vector Embedding + Cosine Similarity | `paraphrase-multilingual-MiniLM-L12-v2` (sentence-transformers) |
| Duplicate Detection — Step 2 | LLM Confirmation                     | Anthropic Claude `claude-sonnet-4-6`                            |
| Content Moderation — Tầng 1  | Keyword Filter (Rule-based)          | In-house (Python)                                               |
| Content Moderation — Tầng 2  | Prompt Engineering (LLM)             | Anthropic Claude `claude-sonnet-4-6`                            |
| Config Validation            | Prompt Engineering (LLM)             | Anthropic Claude `claude-sonnet-4-6`                            |

---

## Luồng dữ liệu hoàn chỉnh khi tạo bài viết

```
[1] User tạo bài viết
         │
[2] Spring Boot → POST /ai/analyze { content }
         │   (phân tích nhanh, không ghi DB)
         │   ← { sentiment, sentimentScore, summary }
         │
[3] Spring Boot lưu post vào DB
         │
[4] Spring Boot → POST /ai/pipeline/post { post_id }
         │   ← { task_id, status: "queued" }
         │
[5] Celery Worker (chạy nền):
         │
         ├─ Keyword Filter ──(từ cấm)──→ posts.status = "rejected" ← DỪNG
         │
         ├─ Parallel AI:
         │    ├─ Sentiment → ai_analysis.sentiment_result
         │    │               posts.sentiment_score
         │    ├─ Summary   → ai_analysis.auto_summary
         │    │               posts.summary
         │    ├─ Tags      → ai_analysis.suggested_tags
         │    └─ Duplicate → ai_analysis.duplicate_matches
         │                    (nếu trùng: posts.status = "pending" + notify editors)
         │
         └─ Moderate Post → moderation_logs
                             posts.status = "approved|rejected|needs_review"
                             (hoặc notify editors nếu confidence thấp)
```

---

## Local Model Mode (No External API)

The moderation layer supports two providers:
- `ai_provider=local` (default): local model + rule-based post-processing
- `ai_provider=anthropic`: existing remote LLM flow

Core implementation:
- `ai_server/services/local_moderation.py`
- Integrated in moderation services for post/comment/thread/thread-comment.

Evaluation tooling:
- `ai_server/evaluation/evaluate_moderation.py`
- `ai_server/evaluation/moderation_dataset_sample.jsonl`

Metrics:
- Accuracy, Precision, Recall, F1 (macro)
- Latency: avg/p50/p95
- Ablation: full pipeline vs model-only vs rules-only
