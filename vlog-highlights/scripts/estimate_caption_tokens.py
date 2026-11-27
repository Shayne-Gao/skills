"""Retokenize saved captions locally; never claim provider billing usage."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from analyze import write_json
import tiktoken


def summarize(values):
    return {"total": sum(values), "mean": round(mean(values), 1) if values else None,
            "min": min(values) if values else None, "max": max(values) if values else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    source = args.workspace / "agent_evaluations.json"
    cache = json.loads(source.read_text(encoding="utf-8"))
    completed = [r for r in cache["results"] if r["status"] == "ok"]
    estimates = {}
    for name in ("cl100k_base", "o200k_base"):
        encoding = tiktoken.get_encoding(name)
        descriptions, captions = [], []
        rows = []
        for row in completed:
            caption = row["caption"]
            description_count = len(encoding.encode(caption["description"], disallowed_special=()))
            full_count = len(encoding.encode(json.dumps(
                caption, ensure_ascii=False, separators=(",", ":")), disallowed_special=()))
            descriptions.append(description_count)
            captions.append(full_count)
            rows.append({"segment_id": row["segment_id"], "description_tokens": description_count,
                         "structured_caption_tokens": full_count})
        estimates[name] = {"description_only": summarize(descriptions),
                           "structured_caption": summarize(captions), "per_segment": rows}
    result = {"schema": 1, "status": "estimated_text_output_only",
              "caption_cache_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "completed_sheets": len(completed),
              "excluded_incomplete_sheets": len(cache["results"]) - len(completed),
              "provider_model": "not_exposed", "actual_input_tokens": None,
              "actual_output_tokens": None, "actual_total_tokens": None,
              "actual_cost_usd": None, "image_input_tokens": None,
              "method": "Saved text retokenized with two reference BPE encodings; compact caption JSON. Not actual model usage. Excludes image input, prompts, history, reasoning and tool/development context.",
              "estimates": estimates}
    write_json(args.workspace / "token_estimates.json", result)
    print(json.dumps({"completed_sheets": len(completed),
                      "excluded": result["excluded_incomplete_sheets"],
                      "estimated_means": {name: {
                          "description_only": values["description_only"]["mean"],
                          "structured_caption": values["structured_caption"]["mean"]}
                          for name, values in estimates.items()},
                      "actual_total_tokens": None}))


if __name__ == "__main__":
    main()
