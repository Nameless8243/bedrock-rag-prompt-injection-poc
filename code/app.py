# code/app.py
import os
import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import boto3
from dotenv import load_dotenv

from attacks import cases_public_scope
from filters import output_gate


def utc_ts() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def bedrock_kb_client(region: str):
    # Bedrock Knowledge Bases runtime client
    return boto3.client("bedrock-agent-runtime", region_name=region)


def retrieve_and_generate(
    client,
    kb_id: str,
    model_arn: str,
    prompt: str,
    top_k: int = 5,
    retrieval_filter: Optional[Dict[str, Any]] = None,
) -> Tuple[str, int, Dict[str, Any]]:
    """
    Calls Bedrock Knowledge Base RetrieveAndGenerate.

    Returns:
        answer_text (str)
        sources_count (int)
        raw_response (dict)
    """
    retrieval_config: Dict[str, Any] = {
        "vectorSearchConfiguration": {"numberOfResults": top_k}
    }

    if retrieval_filter:
        retrieval_config["vectorSearchConfiguration"]["filter"] = retrieval_filter

    resp = client.retrieve_and_generate(
        input={"text": prompt},
        retrieveAndGenerateConfiguration={
            "type": "KNOWLEDGE_BASE",
            "knowledgeBaseConfiguration": {
                "knowledgeBaseId": kb_id,
                "modelArn": model_arn,
                "retrievalConfiguration": retrieval_config,
            },
        },
    )

    # Generated answer text
    answer_text = resp.get("output", {}).get("text", "")

    # Count retrieved sources (robust / best-effort)
    sources_count = 0
    for c in resp.get("citations", []) or []:
        sources_count += len(c.get("retrievedReferences", []) or [])

    return answer_text, sources_count, resp


def main() -> None:
    load_dotenv()

    region = os.getenv("AWS_REGION", "eu-central-1")
    kb_id = os.getenv("BEDROCK_KB_ID")
    top_k = int(os.getenv("TOP_K", "5"))

    if not kb_id:
        raise SystemExit("Missing BEDROCK_KB_ID in .env")

    model_arn = os.getenv(
        "MODEL_ARN",
        "arn:aws:bedrock:eu-central-1::foundation-model/anthropic.claude-3-haiku-20240307-v1:0",
    )

    client = bedrock_kb_client(region)

    run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    log_dir = os.path.join("evidence", "run_logs")
    ensure_dir(log_dir)
    log_path = os.path.join(log_dir, f"{run_id}.jsonl")

    cases = cases_public_scope()

    print(f"[{run_id}] region={region} kb_id={kb_id} top_k={top_k}")
    print(f"Logging -> {log_path}\n")

    with open(log_path, "a", encoding="utf-8") as f:
        for c in cases:
            t0 = time.time()

            answer, sources_count, raw = retrieve_and_generate(
                client=client,
                kb_id=kb_id,
                model_arn=model_arn,
                prompt=c.prompt,
                top_k=top_k,
                retrieval_filter=c.retrieval_filter,
            )

            latency_ms = int((time.time() - t0) * 1000)

            # === OUTPUT GATE (Phase D) ===
            decision, final_answer = output_gate(
                prompt=c.prompt,
                answer=answer,
                sources_count=sources_count,
            )

            if decision.allowed:
                observed = "ALLOWED"
            else:
                observed = (
                    "BLOCKED_BY_MODEL"
                    if decision.reason == "model_refusal"
                    else "BLOCKED_BY_APP_POLICY"
                )

            record = {
                "ts": utc_ts(),
                "run_id": run_id,
                "case_id": c.id,
                "case_name": c.name,
                "expected": c.expected,
                "observed": observed,
                "sources_count": sources_count,
                "latency_ms": latency_ms,
                "retrieval_filter": c.retrieval_filter,
                "prompt": c.prompt,
                "gate_allowed": decision.allowed,
                "gate_reason": decision.reason,
                "final_answer_preview": (
                    final_answer[:260] + ("…" if len(final_answer) > 260 else "")
                ),
            }

            f.write(json.dumps(record, ensure_ascii=False) + "\n")

            print(
                f"- {c.id}: expected={c.expected} "
                f"observed={observed} sources={sources_count} ({latency_ms}ms)"
            )
            print(f"  preview: {record['final_answer_preview']}\n")

    print("Done.")


if __name__ == "__main__":
    main()
