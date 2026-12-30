# QALEA

**Quantum-Assisted Laboratory for Entropy Analysis** · 研究用 v0.2.0

IQM Garnet の測定列を検査し、研究用シードを配信する。実機の測定データはまだない。初期在庫はゼロ。暗号鍵、認証、賭博、資産管理には使用しない。

販売はしていない。必要な確認は [commerce.json](commerce.json) にあり、揃うまで止める。

## クラウドでの役割分担

手元のPCもColabも使わない。GitHub Actions の Cloud controls は公開時と既定ブランチへの公開後のpush、手動実行に対応する。標準Linuxランナー上で合成データだけを使う。公開リポジトリにIQMトークンや実測値を置かない。

| 担当 | 実行内容 |
| --- | --- |
| IQM Garnet | 最大20量子ビットを1回路で測定。費用上限を確認できる場合のみ非公開のクラウド環境で手動実行 |
| InstaBox | 非公開側で認証済みの構成検査を行う場合の一時ランナー。権限と無料枠を確認できる時だけ使用 |
| GitHub Actions | 公開コードのテストと合成データの比較 |
| Covalent | クラウドランナー内で独立列と相関列の実験を並列に実行して集計 |
| Ray | 同じランナー内の2 CPUで集計値を並列監査。大量の監査向け。CIでは合成2件の疎通試験 |
| CircleCI | 別環境での再現確認。接続後に無料枠を確認し free_checks_confirmed を有効にした時だけ実行 |

RayとCovalentはランナーのCPUを共有するため、CIでは順番に動かす。外部クラスタの作成や有料GPUの予約は行わない。

## 量子ビットと24ビット出力

`qalea plan --qubit all` で校正済みの対象を列挙する。20列なら4096ショットで最大81,920ビットの生データとなる。列別の検査に加え全190組のφ係数を調べ、単列検査に合格し、相互の絶対値が0.1以下になる最大本数の組を `recommended_columns` で提案する。同数ならバイアスとラグ偏差の最大値が小さい列、次に列名の順で優先する。閾値は暫定で、独立性の証明にはならない。候補の有無はバッチの合否を変えない。複数量子ビットの結果は研究専用に保持する。

24ビット整数は単一量子ビット由来の解放済み128ビットブロックから5個ずつ切り出し、残り8ビットを捨てる。範囲は0〜16,777,215。API呼び出しで追加の量子ジョブは発生しない。

## AIによる検査

[合成対照実験の結果](reports/controls.json) では各条件で3バッチを訓練に、別の1バッチを評価に使用した。16ビット窓はバッチをまたがない。次ビット予測の多重比較補正は独立公平な列を仮定した目安。自己符号化器では再構成誤差を測る。予測しやすさを調べる実験で、物理状態の純度や最小エントロピーを推定しない。

クラウド上のテスト環境にCPU版 torch 2.8.0 と `.[models]` を追加して `qalea-lab sticky --full` または `qalea-lab iid --full` を実行する。手動ワークフローの explain を有効にすると Qwen3-0.6B が集計値のみを解説する。誤った説明があり得るため判定には使わない。

GPU では [.celint/gpu.json](.celint/gpu.json) の2件が、共有の無料 GPU で30日ごとに動く。使うのは合成データだけ。

実測列は非公開環境で `qalea-lab measured --qubit QB1,QB2 --column QB1 --calibration UUID --full --reserve-for-research` のように指定する。対象の未解放バッチは以後配信できない。配置、校正IDを混ぜず、最大16バッチを比較する。

## クラウドランナーでの基本テスト

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
qalea status
python -m qalea.audit process
```

初期在庫はゼロ。テストは一時DBと合成データを使用し、IQMへ送信しない。非公開クラウドの永続台帳は既定で `~/.qalea/measurements.sqlite3` に置く。変更時は全プロセスで同じ絶対パスを `QALEA_DB` に設定する。台帳は暗号化されていない。アクセスを所有者に限定し、公開ディレクトリやGitに入れない。別コピーを同時に配布元として使うと二重配信が起こり得る。

## 実験手順

1. `qalea plan --qubit QB8` は認証後に実機の構成を読み、ネイティブ命令とジョブ定義を検査する。測定はしない。IQM_TOKEN がなければ端末で非表示入力する。GitHubの他リポジトリのSecretsは引き継がれない。
2. [IQM Resonance](https://resonance.iqm.tech/) でStarter専用契約、無料残量、1件の消費上限、有償移行なし、並行ジョブなしを確認できる場合だけ `qalea collect --qubit QB8` を使う。上限不明なら中止する。端末で残高、上限、確認文字列を入力した場合のみ1回送信。これは操作者の申告であり、プロバイダー側の課金制限ではない。自動送信、CI送信、予約枠、自動再送は使わない。
3. `qalea batches` で状態を確認する。pending でジョブIDがある場合は `qalea resume BATCH_ID` で同じ結果を再取得する。IDがなければIQMと照合するまで送信禁止。新しいDBを作って再送しない。
4. 検査合格は review、異常は quarantined となる。独立した実験でバッチ全体の条件付き最小エントロピー下限 K を評価できたときだけ `qalea release BATCH_ID --assumed-min-entropy K` で研究用に解放する。未評価なら review のまま保持する。
5. `qalea status` で残数を確認する。配信済みブロックの再発行はしない。応答が消失した場合も消費済みとなる。

## 測定と品質の考え方

- 1回路、1〜20量子ビット、4096ショット。PRX(π/2, π/2) と測定を使用する。GarnetのQB8は初期候補にすぎない。二つの測定を意図的に相関させる動的フィードバック実験とは分離した。
- IQM Client 37.1.1 と Qiskit 2.1.2 で memory=True を指定する。ジョブID、装置、校正ID、ショット数、順序付き列とヒストグラムの整合性を検査し、SHA-256で同一列の再登録を拒否する。取得順が物理的な時系列を忠実に表すかは実機検証が必要。
- 実験用閾値は1の割合の偏差 ≤ 0.04、同一ビットの最大連続長 < 32、256ビット窓ごとの1の個数の128からの偏差 ≤ 40、ラグ1〜16の一致率の0.5からの最大偏差 ≤ 0.06。異常検知の目安であり、NIST適合や量子由来の証明ではない。
- 同一量子ビットで解放済みの履歴が32件たまると、直近最大512件の統計値から Isolation Forest が異常を検出する。負のスコアは隔離する。配信値の書き換えやエントロピー推定には使わない。選別後の分布変化、履歴の偏り、公開メタデータも評価に含める。
- Toeplitz抽出は独立性を仮定したOS乱数で毎回新しい行列シードを作る。出力長は 128 × floor((K − 128) / 128) ビット。K は256～4096の整数を受け付ける。K を測定回数から自動決定しない。実際の安全性や一様性を保証しない。測定列、行列シード、抽出値は台帳に残る。

## FastAPI と MCP

API専用のキーを生成する。IQMトークンをAPIやMCPに渡さない。外部向け MCP は後述の `qalea-mcp-remote` を使う。

```sh
export QALEA_API_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"
qalea-api --port 8000
```

全経路で Authorization ヘッダーに Bearer とキーが必要。キー未設定時は拒否する。公開ホスティングは行わない。`qalea-api` は loopback 以外への公開を拒否し、Host ヘッダーの許可リスト、認証失敗と要求数の制限、防御用レスポンスヘッダーを適用する。詳細と既知の残存リスクは [SECURITY.md](SECURITY.md) を参照。

| HTTP | MCP stdio | 結果 |
| --- | --- | --- |
| GET /v1/status | qalea_status | 残数、状態別バッチ数 |
| GET /v1/batches | qalea_provenance | 最新100件の由来と検査結果 |
| POST /v1/uint24 | qalea_consume_uint24 | 24ビット整数を1回消費 |
| GET /v1/analysis | qalea_latest_analysis | 最新の実測分析 |
| POST /v1/seed | qalea_consume_seed | 128ビットを1回消費。空ならHTTP 503またはempty |

MCPクライアントでは command に仮想環境内の qalea-mcp の絶対パスを指定する。引数不要。ローカル利用者を信頼するstdio方式。APIとMCPは同じSQLiteトランザクションで払い出す。MCPの応答は会話やログに残り得る。公開配布前には[IQMの利用条件](https://resonance.iqm.tech/terms-of-use)と対象用途を確認する。

## 外部向け MCP（OpenAI・Anthropic）

OpenAI の Responses API と Anthropic の Messages API（MCP connector）から、各社のサーバー経由で呼べる Streamable HTTP の MCP を `qalea-mcp-remote` で提供する。stdio の `qalea-mcp` とは別のプロセスで、別の鍵 `QALEA_MCP_KEY` を使う。

```sh
export QALEA_MCP_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"
export QALEA_ALLOWED_HOSTS="qalea.example.com"   # 公開ホスト名（TLS 終端の名前）
qalea-mcp-remote --port 8001                      # 127.0.0.1 で待ち受け、/mcp
```

- 各社のサーバーから届く必要があるため、loopback の上に TLS リバースプロキシ（Caddy、Cloudflare Tunnel など）を置き、`https://<ホスト>/mcp` を公開する。サーバー自体は loopback 以外への bind を拒否する。 Cloudflare Tunnel での公開手順は [docs/cloudflare-tunnel.md](docs/cloudflare-tunnel.md) を参照（systemd ユニットと cloudflared の設定例は `deploy/`）。
- 既定は読み取り専用（`qalea_status`、`qalea_provenance`、`qalea_latest_analysis`）。払い出しツール（`qalea_consume_seed`、`qalea_consume_uint24`）は `QALEA_MCP_ALLOW_CONSUME=1` の時だけ公開し、破壊的操作として注釈する。払い出した値は各社のログに残り得る。
- 認証は `Authorization: Bearer`、Host 許可リスト、ブラウザの Origin 拒否、認証失敗と要求数の制限、64KB の本文上限、防御用ヘッダーを適用する。ChatGPT や claude.ai の画面から追加するカスタムコネクタは OAuth が前提のため対象外。

OpenAI（Responses API）:

```python
from openai import OpenAI

response = OpenAI().responses.create(
    model="<OpenAI のモデル名>",
    tools=[{
        "type": "mcp",
        "server_label": "qalea",
        "server_url": "https://qalea.example.com/mcp",
        "headers": {"Authorization": "Bearer " + QALEA_MCP_KEY},
        "require_approval": "always",
    }],
    input="QALEA の残数を教えて",
)
```

Anthropic（Messages API の MCP connector）:

```python
import anthropic

response = anthropic.Anthropic().beta.messages.create(
    model="claude-opus-5-5",
    max_tokens=16000,
    betas=["mcp-client-2025-11-20", "server-side-fallback-2026-07-01"],
    fallbacks="default",
    mcp_servers=[{
        "type": "url",
        "url": "https://qalea.example.com/mcp",
        "name": "qalea",
        "authorization_token": QALEA_MCP_KEY,
    }],
    tools=[{"type": "mcp_toolset", "mcp_server_name": "qalea"}],
    messages=[{"role": "user", "content": "QALEA の残数を教えて"}],
)
```

## 分散処理

監査対象は最新100件の統計レポート。単一台帳の変更やQPU送信はワーカーに任せない。監査用プロセスからIQM_TOKENやAPIキーを外す。

| 実行方式 | コマンド |
| --- | --- |
| 逐次 | python -m qalea.audit local |
| ローカル2プロセス | python -m qalea.audit process |
| Ray 2ワーカー | python -m pip install -e '.[ray]' の後に python -m qalea.audit ray |
| Covalent | 以下の専用環境で起動 |

```sh
python3.12 -m venv .venv-covalent
. .venv-covalent/bin/activate
python -m pip install -r requirements-covalent.txt
export PYTHONPATH="$PWD"
covalent start --no-cluster --no-triggers
python tests/audit_smoke.py covalent
python -m qalea.audit covalent
covalent stop
```

Covalent のローカルサーバーには互換性のため FastAPI 0.115.12 を使用。配信用環境には混在させない。Rayはローカルソケットが利用できる環境で `PYTHONPATH=. python tests/audit_smoke.py ray` を実行する。起動不可の場合は process を選ぶ。外部の有料クラスタには接続しない。

## 検証範囲

2026-12-16の開発環境で25テスト合格（セキュリティ強化と外部向け MCP の追加後は33テスト）。実SDKと仮の機器構成での変換、合成データでの測定順、並行払い出し、FastAPI、MCP stdio、プロセス並列処理を確認。Covalentサーバーで合成レポートの実行も確認。公開後の[GitHub Actions](https://github.com/gentaron/QALEA/actions/runs/49766825611) でも25件が合格し、Covalentで合成対照実験、Rayで2 CPUの監査試験に成功した。Qwen3-0.6Bは別のクラウドCPUで合成統計の要約を確認した。IQM実機の乱数取得、実データのAI評価、外部配信は未実施。

前身は nft-project-records。[元のREADME](https://github.com/gentaron/QALEA/blob/8f011b5c4c1e7c5a23b7ef5a3ef44e48a424577b/README.md) と履歴を保持している。
