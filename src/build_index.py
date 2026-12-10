# ナレッジをベクトル化してS3へアップロード

import json
import os
from pathlib import Path
import boto3
from dotenv import load_dotenv

load_dotenv()  # .env が存在すれば読み込み、Lambda上（ファイルなし）では何もしない

REGION = os.environ.get("AWS_REGION", "ap-northeast-1")
BUCKET_NAME = os.environ["KNOWLEDGE_S3_BUCKET"]
EMBED_MODEL_ID = "cohere.embed-multilingual-v3"

bedrock = boto3.client("bedrock-runtime", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)


def get_embedding(text: str) -> list[float]:
    body = json.dumps({"texts": [text[:2000]], "input_type": "search_document"})
    res = bedrock.invoke_model(modelId=EMBED_MODEL_ID, body=body)
    return json.loads(res["body"].read())["embeddings"][0]


def main():
    base_dir = Path(__file__).resolve().parent.parent
    docs = []

    # 1. Runbook (Markdown) の読み込み
    for md_file in (base_dir / "knowledge" / "runbooks").glob("*.md"):
        content = md_file.read_text(encoding="utf-8")
        docs.append({
            "type": "runbook",
            "id": md_file.name,
            "title": md_file.stem,
            "content": content,
            "embedding": get_embedding(content),
        })

    # 2. 過去障害履歴 (JSON) の読み込み
    incidents_path = base_dir / "knowledge" / "past_incidents.json"
    for inc in json.loads(incidents_path.read_text(encoding="utf-8")):
        text = f"{inc['id']} {inc['title']}\n対応結果: {inc['resolution']}"
        docs.append({
            "type": "incident",
            "id": inc["id"],
            "title": inc["title"],
            "content": text,
            "embedding": get_embedding(text),
        })

    s3.put_object(
        Bucket=BUCKET_NAME,
        Key="knowledge_index.json",
        Body=json.dumps(docs, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"Uploaded {len(docs)} documents to s3://{BUCKET_NAME}/knowledge_index.json")


if __name__ == "__main__":
    main()