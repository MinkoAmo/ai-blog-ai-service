"""
Offline evaluation for local moderation pipeline:
- Precision / Recall / F1
- Latency (avg, p50, p95)
- Ablation: full vs model_only vs rules_only

Run:
  python -m ai_server.evaluation.evaluate_moderation --dataset ai_server/evaluation/moderation_dataset_sample.jsonl
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from statistics import mean

from sklearn.metrics import classification_report

from ai_server.services.local_moderation import get_local_moderation_engine


def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    data = sorted(values)
    k = (len(data) - 1) * p
    f = int(k)
    c = min(f + 1, len(data) - 1)
    if f == c:
        return data[f]
    return data[f] + (data[c] - data[f]) * (k - f)


def run_variant(rows: list[dict], *, use_model: bool, use_rules: bool) -> dict:
    engine = get_local_moderation_engine()
    y_true: list[str] = []
    y_pred: list[str] = []
    latencies_ms: list[float] = []

    for row in rows:
        title = row.get("title", "") or ""
        content = row.get("content", "") or ""
        label = row.get("label", "needs_review")

        start = time.perf_counter()
        result = engine.moderate(
            title=title,
            content=content,
            use_model=use_model,
            use_rules=use_rules,
        )
        elapsed = (time.perf_counter() - start) * 1000

        latencies_ms.append(elapsed)
        y_true.append(label)
        y_pred.append(result["result"])

    report = classification_report(
        y_true,
        y_pred,
        labels=["approved", "rejected", "needs_review"],
        output_dict=True,
        zero_division=0,
    )

    return {
        "samples": len(rows),
        "macro_f1": report["macro avg"]["f1-score"],
        "macro_precision": report["macro avg"]["precision"],
        "macro_recall": report["macro avg"]["recall"],
        "accuracy": report["accuracy"],
        "latency_ms": {
            "avg": mean(latencies_ms) if latencies_ms else 0.0,
            "p50": percentile(latencies_ms, 0.5),
            "p95": percentile(latencies_ms, 0.95),
        },
        "detail": report,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        default="ai_server/evaluation/moderation_dataset_sample.jsonl",
        help="Path to JSONL dataset with fields: title/content/label",
    )
    parser.add_argument(
        "--output",
        default="ai_server/evaluation/eval_result.json",
        help="Where to write evaluation JSON result",
    )
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    rows = load_jsonl(dataset_path)

    result = {
        "dataset": str(dataset_path),
        "full_pipeline": run_variant(rows, use_model=True, use_rules=True),
        "ablation_model_only": run_variant(rows, use_model=True, use_rules=False),
        "ablation_rules_only": run_variant(rows, use_model=False, use_rules=True),
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

