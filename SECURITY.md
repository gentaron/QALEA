# セキュリティ方針

QALEA は研究用です。配信値を暗号鍵、認証、賭博、資産管理に使わないでください。

## 脆弱性の報告

公開 Issue に書かず、GitHub の「Security」タブから非公開で報告してください（Private vulnerability reporting）。再現手順、影響、対象コミットを添えてください。

## 守るもの

| 資産 | 置き場所 | 方針 |
| --- | --- | --- |
| IQM_TOKEN | 操作者の端末入力のみ | 読み込み直後に環境変数から消去。API、MCP、監査、実験の各プロセスには渡さない |
| QALEA_API_KEY | API プロセスの環境変数のみ | 32文字以上。未設定・短すぎる場合は全経路で 401、起動コマンドも拒否 |
| 台帳 SQLite | `~/.qalea/measurements.sqlite3` か `QALEA_DB` | 所有者のみ 0600。シンボリックリンク、他ユーザー所有、ワールド書込可能ディレクトリ（sticky なし）を拒否。削除領域はゼロ埋め（secure_delete） |
| QALEA_MCP_KEY | 外部向け MCP プロセスの環境変数のみ | 32文字以上。REST とは別の鍵にして、片方だけ失効できるようにする |
| 配信済みブロック | 台帳 | 1回だけ払い出し。再発行しない |

## API の防御

- 全経路で Bearer 認証。比較は定数時間。
- Host ヘッダーを許可リスト（既定 `127.0.0.1,localhost,[::1]`、`QALEA_ALLOWED_HOSTS` で変更）で検査し、DNS リバインディングを防ぐ。
- 同じ接続元からの認証失敗は既定で1分10回まで。超えると正しいキーでも1分間 429。認証済みリクエストは既定で1分120回まで（`QALEA_AUTH_FAILURES_PER_MINUTE`、`QALEA_REQUESTS_PER_MINUTE`）。カウンターはプロセス内メモリにあるため、ワーカー1つで動かす。
- 全応答に `no-store`、`nosniff`、`X-Frame-Options: DENY`、`default-src 'none'` の CSP などを付ける。ドキュメントと OpenAPI は無効。
- `qalea-api` は loopback 以外への bind を拒否する。Server ヘッダー、アクセスログ、プロキシヘッダーの信頼は無効。外部公開が必要なら loopback の上に TLS リバースプロキシを置き、`QALEA_ALLOWED_HOSTS` にその名前を加える。`QALEA_ALLOW_REMOTE=1` は内容を理解した場合だけ使う。

## 外部向け MCP の防御

- `qalea-mcp-remote` は REST と同じ Host 許可リスト、Bearer 認証、失敗回数と要求数の制限、防御ヘッダーを使う（要求数は `QALEA_MCP_REQUESTS_PER_MINUTE`、既定120回/分）。
- Origin ヘッダー付きの要求（ブラウザ）は拒否し、OpenAI・Anthropic のサーバー間呼び出しだけを想定する。本文は64KBまで。セッションを持たない stateless 方式。
- 既定で読み取り専用。払い出しツールは `QALEA_MCP_ALLOW_CONSUME=1` の時だけ公開する。外部へ出た値は各社のログに残り得るため、研究用途に限る。
- リバースプロキシ経由では接続元がすべて loopback に見えるため、回数制限は全体で共有される。プロキシ側にも回数制限を置く。
- 公開は Cloudflare Tunnel を推奨する（受信ポートを開けない、`/mcp` だけを公開、エッジで WAF と IP ごとの回数制限）。手順は [docs/cloudflare-tunnel.md](docs/cloudflare-tunnel.md)。

## CI とサプライチェーン

- GitHub Actions はコミット SHA で固定し、`contents: read` のみ、checkout の認証情報は残さない。CI に IQM の Secrets を置かない。
- `Security checks` ワークフローが push、PR、毎週月曜に ruff（S ルール）、bandit、pip-audit、テスト、秘密情報らしきファイルの検出を行う。
- Dependabot が pip と Actions の更新を毎週提案する。

## 既知の残存リスク

- Covalent 用の隔離環境は互換性のため FastAPI 0.115.12 と Starlette 0.46.2 を固定しており、Starlette の既知脆弱性（Host/パス検証、Range・multipart の DoS など）が該当する。合成データ専用で、ローカルの一時ランナー上だけで起動し、台帳や鍵を渡さない前提で許容している。CI では報告のみ（失敗扱いにしない）。
- 台帳は暗号化されていない。ディスク暗号化された非公開環境で運用する。
- MCP は stdio でローカル利用者を信頼する。応答は会話ログに残り得る。
- root で動かすとファイル権限の検査は実質的に意味を持たない。専用の一般ユーザーで動かす。

## リポジトリ設定で有効にしてほしいもの

コードでは設定できないため、GitHub のリポジトリ設定で次を有効にしてください。

1. Secret scanning と Push protection
2. Private vulnerability reporting
3. Dependabot alerts / security updates
4. Code scanning（CodeQL の Default setup）
5. 既定ブランチの保護（PR 必須、`Security checks` の合格必須、force push 禁止）
