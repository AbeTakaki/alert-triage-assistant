# S3検索＋Bedrock推論（初期対応ガイド生成）
import json
import math
import os
import boto3

REGION = os.environ.get("AWS_REGION", "ap-northeast-1")
BUCKET_NAME = os.environ.get("KNOWLEDGE_S3_BUCKET", "")
EMBED_MODEL_ID = "cohere.embed-multilingual-v3"
LLM_MODEL_ID = os.environ.get("BEDROCK_LLM_MODEL_ID", "jp.anthropic.claude-haiku-5-5")

bedrock = boto3.client("bedrock-runtime", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)

# Lambdaウォームスタート用のインメモリキャッシュ
_INDEX_CACHE = None


def _load_index() -> list[dict]:
    global _INDEX_CACHE
    if _INDEX_CACHE is None:
        obj = s3.get_object(Bucket=BUCKET_NAME, Key="knowledge_index.json")
        _INDEX_CACHE = json.loads(obj["Body"].read().decode("utf-8"))
    return _INDEX_CACHE


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _search_knowledge(query: str, top_k: int = 3) -> list[dict]:
    body = json.dumps({"texts": [query[:2000]], "input_type": "search_query"})
    res = bedrock.invoke_model(modelId=EMBED_MODEL_ID, body=body)
    q_vec = json.loads(res["body"].read())["embeddings"][0]

    docs = _load_index()
    scored = [(_cosine_similarity(q_vec, d["embedding"]), d) for d in docs]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in scored[:top_k]]


def generate_triage_guide(alert: dict) -> str:
    query = f"{alert['title']}\n{alert.get('description', '')}"
    references = _search_knowledge(query, top_k=3)
    ref_text = "\n\n".join(
        f"[{r['type'].upper()}: {r['id']}]\n{r['content']}" for r in references
    )

    system_prompt = (
        "あなたはSREの一次対応（トリアージ）を支援するAIアシスタントです。"
        "与えられたアラート情報、運用手順書（Runbook）、過去障害履歴をもとに、"
        "エンジニアが初動5分で判断できる調査ガイドをMarkdown形式で出力してください。\n"
        "出力構成:\n"
        "### 1. 初動トリアージ判定（即時エスカレーション要否）\n"
        "### 2. 参照したRunbook・過去類似障害\n"
        "### 3. 推奨アクション・確認チェックリスト"
    )

    user_prompt = (
        f"## 発生アラート\n"
        f"- タイトル: {alert['title']}\n"
        f"- ホスト/タグ: {alert.get('tags', [])}\n"
        f"- 発生回数(直近7日): {alert.get('occurrence_count', 1)}回\n"
        f"- 詳細: {alert.get('description', '')}\n\n"
        f"## 関連ナレッジ\n{ref_text}"
    )

    response = bedrock.converse(
        modelId=LLM_MODEL_ID,
        system=[{"text": system_prompt}],
        messages=[{"role": "user", "content": [{"text": user_prompt}]}],
        inferenceConfig={"maxTokens": 4096},
    )

    # reasoningContent（思考ブロック）を除外して最終テキストのみ抽出
    blocks = response["output"]["message"]["content"]
    text_parts = [b["text"] for b in blocks if "text" in b]
    header = "> **AI Initial Triage Assistant**（Runbookおよび過去障害履歴から自動生成）\n\n"
    return header + "\n".join(text_parts)