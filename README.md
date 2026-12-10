# SRE Alert Triage Assistant

運用現場における定常アラートの初期調査（トイル）を自動化する、サーバーレス構成の **AI一次トリアージアシスタント** です。  
アラート検知時に過去の類似インシデントと運用手順書（Runbook）をRAG（検索拡張生成）で照合し、初動5分で対応方針を判断できる調査ガイドを GitHub Issues へ自動投稿します。

---

## 1. 背景と解決したい課題（Why）

日々のシステム運用では、定期バッチによる一時的なリソーススパイクや既知の警告など、頻発するアラートの一次切り分けに多くの運用工数（トイル）が割かれています。

* **課題:** アラート発生のたびに「過去の類似障害履歴の検索」「Runbookの確認」「即時エスカレーション要否の判断」を人間が手作業で行っており、1件あたり10〜15分の初動調査コストと属人化が発生していた。
* **アプローチ:** アラート起票と連動して、ナレッジベース（Runbook＋過去障害履歴）から類似事例を自動検索し、初動チェックリストとエスカレーション判断を自動コメントする仕組みを構築。**MTTR（平均復旧時間）の短縮とオンコール負荷の軽減** を実現します。

---

## 2. システムアーキテクチャ

```mermaid
flowchart LR
    A[Alert Event / Trigger<br>擬似アラート・EventBridge] --> B[AWS Lambda<br>Python 3.12]
    B -->|1. 重複確認 & 障害Issue起票| C[GitHub Issues API]
    B -->|2. 類似ナレッジ検索<br>ウォームスタート時メモリキャッシュ| D[(Amazon S3<br>knowledge_index.json)]
    B -->|3. ベクトル化 & 初期対応ガイド生成| E[Amazon Bedrock<br>Cohere Embed / Claude Haiku]
    E -->|4. AIトリアージコメント投稿| C
```

### ディレクトリ構成

```text
sre-alert-triage-assistant/
├── knowledge/
│   ├── runbooks/
│   │   └── cpu-high.md            # 運用手順書（Runbook）
│   └── past_incidents.json        # 過去の障害対応履歴ナレッジ
├── src/
│   ├── build_index.py             # ナレッジをベクトル化しS3へインデックス登録
│   ├── ai_triage.py               # コサイン類似度検索 & Bedrockによるガイド生成
│   └── handler.py                 # Lambdaハンドラ（重複チェック・起票・AI処理の隔離実行）
├── .env.example                   # 環境変数テンプレート
├── .gitignore
├── requirements.txt
└── README.md
```

---

## 3. 技術選定とSRE視点での設計ポイント

### ① コスト最適化（FinOps）と現実的な技術選定
* **S3 + インメモリ・コサイン類似度検索の採用:**  
  数MB・数千件規模の社内ナレッジに対して Amazon OpenSearch Serverless 等の常時稼働ベクトルDBを導入すると月額数万円の固定費が発生します。データ特性を見極め、事前ベクトル化した JSON インデックスを Amazon S3 に配置し、Lambda のコンテナ実行中はメモリキャッシュする構成を採用しました。
* **ランニングコスト（TCO）:**  
  月間 100〜150 件のアラート発生規模において、**月額 約30〜50円（$0.20〜$0.30）** で運用可能です。

### ② 信頼性・フェイルセーフ設計（Graceful Degradation）
* **クリティカルパスとAI推論処理の隔離:**  
  監視運用において最も重要な「障害Issueの起票」を絶対に止めないため、AI生成・コメント投稿処理を `try-except` で分離しています。Bedrock の API タイムアウトやレスポンス異常が発生した場合でも、エラーログのみ出力して **Issue の起票自体は 100% 完了する設計** にしています。

### ③ セキュリティとメンテナンス性
* **最小権限（Least Privilege）とシークレット分離:**  
  AWS サービスの認証は IAM ロールで完結させ、外部連携用の `GITHUB_TOKEN` は Fine-grained Personal Access Token（対象リポジトリの `Issues: Read and write` 権限のみ）を使用。ローカル検証時は `.env`（Git管理外）から環境変数を読み込み、本番 Lambda 環境では環境変数設定へシームレスに切り替わる構成としています。

### ④ 実装上の工夫・トラブルシューティング実績
* **推論モデルのレスポンス構造への対応:** Amazon Bedrock Converse API において、思考ブロック（`reasoningContent`）を含む出力から最終回答テキストブロックのみを安全に抽出するパース処理を実装。
* **出力トークン上限のチューニング:** 調査ガイドとチェックリストが途中で途切れないよう `maxTokens` とプロンプト構造を最適化。

---

## 4. ローカル環境でのセットアップ・動作確認手順

個人の AWS アカウントと GitHub リポジトリを用いて、ローカル環境から結合テストを実行できます。

### 前提条件
* Python 3.11 以上
* AWS CLI 設定済み（対象アカウントに S3 および Amazon Bedrock の `cohere.embed-multilingual-v3` / `claude-haiku` 実行権限があること）
* GitHub Fine-grained Personal Access Token（対象リポジトリの `Issues: Read and write` 権限）

### Step 1: リポジトリのクローンと依存パッケージのインストール

```powershell
git clone [https://github.com/your-username/sre-alert-triage-assistant.git](https://github.com/your-username/sre-alert-triage-assistant.git)
cd sre-alert-triage-assistant

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Step 2: 環境変数の設定

`.env.example` をコピーして `.env` を作成し、ご自身の環境に合わせて値を設定します。

```powershell
Copy-Item .env.example .env
```

```dotenv
AWS_REGION=ap-northeast-1
KNOWLEDGE_S3_BUCKET=your-sre-triage-knowledge-bucket
BEDROCK_LLM_MODEL_ID=jp.anthropic.claude-haiku-5-5

GITHUB_TOKEN=github_pat_xxxxxxxxxxxxxxxxxxxx
GITHUB_REPO=your-username/sre-alert-triage-assistant
```

### Step 3: S3バケットの作成とナレッジインデックスの登録

`knowledge/` 配下の Runbook と過去障害履歴をベクトル化し、S3 にアップロードします。

```powershell
$env:PYTHONUTF8="1"
aws s3 mb s3://your-sre-triage-knowledge-bucket --region ap-northeast-1

python src/build_index.py
# 出力例: Uploaded 3 documents to s3://your-sre-triage-knowledge-bucket/knowledge_index.json
```

### Step 4: 擬似アラートの投入（Issue自動起票 & AIコメント投稿テスト）

#### パターンA：定期バッチによる一時スパイク（トリアージ・静観検討ルート）

```powershell
$env:PYTHONPATH="src"

python -c "
from handler import lambda_handler
res = lambda_handler({
    'title': '[Alert] web-prod-01 CPU utilization > 85%',
    'tags': ['env:prod', 'role:web'],
    'occurrence_count': 4,
    'description': '毎日03:00頃にCPU使用率が88%まで上昇し、10分程度で自然復旧しています。'
}, None)
print(res)
"
```

#### パターンB：本番DBの高負荷（即時エスカレーション判定ルート）

```powershell
$env:PYTHONPATH="src"

python -c "
from handler import lambda_handler
res = lambda_handler({
    'title': '[Alert] db-prod-master CPU utilization > 92%',
    'tags': ['env:prod', 'role:database'],
    'occurrence_count': 1,
    'description': '本番DBサーバーでCPU使用率92%超が20分間継続しています。'
}, None)
print(res)
"
```

実行後、GitHub リポジトリの **「Issues」タブ** に新規 Issue が起票され、数秒後に Runbook と過去事例に基づいた初期調査ガイドが自動コメントされることを確認できます。

---

## 5. 今後の拡張予定（Roadmap）

* **インフラのコード化（IaC）:** Terraform による AWS Lambda・S3・IAM ロール・EventBridge スケジュールの自動構築
* **CI/CD パイプライン:** GitHub Actions を用いた `knowledge/` 更新時の自動インデックス再生成（S3 自動同期）とテスト実行
* **CloudWatch Alarm 連携:** 擬似メトリクス異常から Amazon SNS 経由で Lambda をトリガーするエンドツーエンド監視の実装