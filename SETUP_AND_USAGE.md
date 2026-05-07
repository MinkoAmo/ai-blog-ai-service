# AIModeration - Installation & Usage

## 1) Requirements
- Python 3.11+ (khuyến nghị)
- Redis (cho Celery)
- MySQL (dùng chung DB với backend)

## 2) Setup
```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
```

## 3) Environment
Tạo `.env` từ `.env.example` và cấu hình:
- DB connection
- Redis URL
- LLM/API keys
- `AI_MOCK_ENABLED` (nếu muốn chạy mock)

## 4) Run API server
```bash
.venv\\Scripts\\python -m uvicorn ai_server.main:app --host 0.0.0.0 --port 8001
```

## 5) Run Celery worker
```bash
.venv\\Scripts\\python -m celery -A ai_server.celery_app.celery_app worker --loglevel=info
```

## 6) Quick test
```bash
curl -X GET "http://localhost:8001/health"
```

## 7) Main endpoints
- `POST /ai/sentiment`
- `POST /ai/summarize`
- `POST /ai/suggest-tags`
- `POST /ai/duplicate-check`
- `POST /ai/moderate/post`
- `POST /ai/pipeline/post`
