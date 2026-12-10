# Lambdaエントリーポイント（重複確認・Issue起票・コメント投稿）
import os
import traceback
import requests
from dotenv import load_dotenv

load_dotenv()

from ai_triage import generate_triage_guide

GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
GITHUB_REPO = os.environ["GITHUB_REPO"]
# ...以下同じ...
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}/issues"
HEADERS = {
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


def _issue_already_open(title: str) -> bool:
    res = requests.get(GITHUB_API, headers=HEADERS, params={"state": "open", "per_page": 100}, timeout=10)
    res.raise_for_status()
    return any(issue["title"] == title for issue in res.json() if "pull_request" not in issue)


def _create_issue(alert: dict) -> int:
    body = (
        f"### アラート概要\n"
        f"- **対象ホスト/タグ:** `{', '.join(alert.get('tags', []))}`\n"
        f"- **直近7日間の発生回数:** {alert.get('occurrence_count', 1)} 回\n\n"
        f"### 詳細メッセージ\n```\n{alert.get('description', '')}\n```"
    )
    payload = {
        "title": alert["title"],
        "body": body,
        "labels": ["incident", "auto-triaged"],
    }
    res = requests.post(GITHUB_API, headers=HEADERS, json=payload, timeout=10)
    res.raise_for_status()
    return res.json()["number"]


def _post_comment(issue_number: int, comment_body: str) -> None:
    url = f"{GITHUB_API}/{issue_number}/comments"
    res = requests.post(url, headers=HEADERS, json={"body": comment_body}, timeout=10)
    res.raise_for_status()


def lambda_handler(event, context):
    """
    テストイベント例:
    {
      "title": "[Alert] web-prod-01 CPU utilization > 85%",
      "tags": ["env:prod", "role:web"],
      "occurrence_count": 4,
      "description": "毎日03:00頃にCPU使用率が88%まで上昇し、10分程度で自然復旧しています。"
    }
    """
    title = event["title"]

    # 1. 重複Issueチェック（クリティカルパス）
    if _issue_already_open(title):
        print(f"Skip: Open issue already exists for '{title}'")
        return {"status": "skipped", "title": title}

    # 2. GitHub Issue 新規起票（クリティカルパス）
    issue_number = _create_issue(event)
    print(f"Created GitHub Issue #{issue_number}")

    # 3. AI初期対応ガイド生成＆コメント投稿（フェイルセーフ隔離）
    try:
        guide_md = generate_triage_guide(event)
        _post_comment(issue_number, guide_md)
        print(f"Posted AI triage comment to Issue #{issue_number}")
    except Exception:
        print(f"[WARN] AI triage failed for Issue #{issue_number}, but issue creation succeeded.")
        traceback.print_exc()

    return {"status": "created", "issue_number": issue_number}