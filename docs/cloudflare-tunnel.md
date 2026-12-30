# Cloudflare Tunnel で外部向け MCP を公開する

`qalea-mcp-remote` を `https://<ホスト>/mcp` として公開し、OpenAI の Responses API と Anthropic の Messages API（MCP connector）から呼べるようにする手順。サーバーのポートは開けない。cloudflared がサーバーから Cloudflare へ外向きに接続し、その接続で要求を受け取る。

```
OpenAI / Anthropic のサーバー
        │ HTTPS（Cloudflare が TLS を終端）
        ▼
Cloudflare エッジ ── WAF・回数制限
        │ トンネル（サーバーから外向きに接続）
        ▼
cloudflared ──► 127.0.0.1:8001 qalea-mcp-remote ──► /var/lib/qalea/measurements.sqlite3
```

公開するのは `/mcp` だけ。REST API（`qalea-api`、8000番）は公開しない。

## 0. 前提

- Linux サーバー（systemd が動く Ubuntu / Debian など）と Python 3.12
- Cloudflare アカウントと、Cloudflare の DNS で管理しているドメイン
- 以下の例ではホスト名を `qalea-mcp.example.com` とする。自分のものに置き換える

## 1. 専用ユーザーで QALEA を入れる

root ではなく専用ユーザー `qalea` で動かす。root だと台帳の権限検査が意味を持たない。

```sh
sudo useradd --system --home-dir /var/lib/qalea --shell /usr/sbin/nologin qalea
sudo git clone https://github.com/gentaron/QALEA.git /opt/qalea
sudo python3.12 -m venv /opt/qalea/.venv
sudo /opt/qalea/.venv/bin/python -m pip install --upgrade pip==26.3.1
sudo /opt/qalea/.venv/bin/pip install /opt/qalea
```

`/opt/qalea` は root 所有のまま、`qalea` ユーザーからは書き込めないようにしておく。

## 2. 鍵と設定を置く

```sh
sudo install -d -m 0755 /etc/qalea
sudo install -m 0600 -o root -g root /opt/qalea/deploy/qalea-mcp.env.example /etc/qalea/mcp.env
python3 -c 'import secrets;print(secrets.token_hex(32))'   # 出力を QALEA_MCP_KEY に使う
sudoedit /etc/qalea/mcp.env
```

`/etc/qalea/mcp.env` で次を設定する。

| 変数 | 値 |
| --- | --- |
| `QALEA_MCP_KEY` | 上で作った64文字。OpenAI・Anthropic にだけ渡す |
| `QALEA_ALLOWED_HOSTS` | `qalea-mcp.example.com`（トンネルのホスト名と完全に同じ） |
| `QALEA_MCP_ALLOW_CONSUME` | 既定 `0`（読み取り専用）。外部のモデルに払い出しを許す場合だけ `1` |

この鍵は REST の `QALEA_API_KEY` とは別にする。Git や共有メモに書かない。

## 3. MCP サーバーを常駐させる

```sh
sudo install -m 0644 /opt/qalea/deploy/systemd/qalea-mcp-remote.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now qalea-mcp-remote
systemctl status qalea-mcp-remote
```

ユニットは 127.0.0.1 だけで待ち受け、loopback 以外への通信を禁止し（`IPAddressDeny=any`）、ファイルシステムは `/var/lib/qalea` 以外を読み取り専用にする。

サーバー上で確認する。

```sh
KEY=$(sudo sed -n 's/^QALEA_MCP_KEY=//p' /etc/qalea/mcp.env)
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8001/mcp \
  -H 'Host: qalea-mcp.example.com'                                   # 401 になる
curl -s http://127.0.0.1:8001/mcp -H 'Host: qalea-mcp.example.com' \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'    # ツール一覧が返る
```

## 4. cloudflared を入れてトンネルを作る

cloudflared は [Cloudflare の公式ダウンロード手順](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) に従って、パッケージリポジトリから入れる（自動更新のため）。

```sh
cloudflared tunnel login                          # ブラウザでドメインを選ぶ
cloudflared tunnel create qalea-mcp               # TUNNEL_UUID と認証ファイルが表示される
cloudflared tunnel route dns qalea-mcp qalea-mcp.example.com
```

認証ファイルと設定を `/etc/cloudflared` に置く。

```sh
sudo install -d -m 0755 /etc/cloudflared
sudo install -m 0600 ~/.cloudflared/<TUNNEL_UUID>.json /etc/cloudflared/
sudo install -m 0644 /opt/qalea/deploy/cloudflared/config.yml.example /etc/cloudflared/config.yml
sudoedit /etc/cloudflared/config.yml               # TUNNEL_UUID とホスト名を置き換える
sudo cloudflared tunnel --config /etc/cloudflared/config.yml ingress validate
sudo cloudflared tunnel --config /etc/cloudflared/config.yml ingress rule https://qalea-mcp.example.com/mcp
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

`ingress rule` で `/mcp` が `http://127.0.0.1:8001` に、それ以外が `http_status:404` に当たることを確かめる。`~/.cloudflared/cert.pem` はトンネル管理用の強い権限を持つため、作業後は安全な場所へ移すか削除する。

ダッシュボードで作るトンネル（トークン方式）を使う場合は、Public Hostname に同じホスト名・パス `^/mcp$`・サービス `http://127.0.0.1:8001` を設定する。

## 5. Cloudflare 側で守りを足す

ダッシュボードの対象ドメインで設定する。

1. **SSL/TLS**：Always Use HTTPS を有効、Minimum TLS Version を 1.2 以上。
2. **WAF のカスタムルール**（動作: Block）。`/mcp` 以外と、MCP が使わないメソッドをエッジで止める。

   ```
   (http.host eq "qalea-mcp.example.com" and
    (http.request.uri.path ne "/mcp" or not http.request.method in {"GET" "POST" "DELETE"}))
   ```

3. **Rate limiting rule**：ホスト名が `qalea-mcp.example.com` の要求を IP ごとに数え、例えば10秒で30回を超えたら Block。トンネル経由ではサーバー側の回数制限が全員で共有されるため、IP ごとの制限はここで行う。
4. **Cloudflare Access は前に置かない**。OpenAI・Anthropic のサーバーはログインできず、Anthropic の MCP connector は追加ヘッダーを送れない。認証は `QALEA_MCP_KEY` が担う。
5. Bot Fight Mode などで各社からの要求が 403 になる場合は、このホスト名を対象から外す。

## 6. 外から確認する

手元の PC から実行する。

```sh
curl -s -o /dev/null -w '%{http_code}\n' https://qalea-mcp.example.com/          # 404 か 403
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://qalea-mcp.example.com/mcp  # 401
curl -s https://qalea-mcp.example.com/mcp \
  -H "Authorization: Bearer $QALEA_MCP_KEY" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'                # ツール一覧
```

ここまで通れば、README の「外部向け MCP」にある OpenAI・Anthropic の例で `https://qalea-mcp.example.com/mcp` を指定して呼べる。

## 7. 運用

| したいこと | 方法 |
| --- | --- |
| 鍵を替える | `/etc/qalea/mcp.env` を書き換えて `sudo systemctl restart qalea-mcp-remote`。各社側の設定も新しい鍵に替える |
| すぐ公開をやめる | `sudo systemctl stop cloudflared`（MCP 本体は動いたまま外から届かなくなる） |
| 完全にやめる | 上に加えて `cloudflared tunnel delete qalea-mcp` と DNS レコードの削除 |
| ログを見る | `journalctl -u qalea-mcp-remote -u cloudflared`。アクセスログは出さない設定 |
| 更新する | `sudo git -C /opt/qalea pull`、`sudo /opt/qalea/.venv/bin/pip install /opt/qalea`、`sudo systemctl restart qalea-mcp-remote` |
| 台帳を CLI で操作する | 同じ台帳を使うため `qalea` ユーザーで実行する：`sudo -u qalea env QALEA_DB=/var/lib/qalea/measurements.sqlite3 /opt/qalea/.venv/bin/qalea status` |

## 確認済みの範囲

- `qalea-mcp-remote` 本体の認証・Host 検査・本文上限は自動テストと実サーバーで確認済み。
- systemd ユニットは `systemd-analyze verify` で文法を確認したが、systemd が動く実機での起動は未確認。サンドボックス設定で起動しない場合は `journalctl -u qalea-mcp-remote` を見て該当行を外す。
- cloudflared の設定は YAML として正しいことだけを確認した。実際のトンネル接続、WAF と回数制限のルール、OpenAI・Anthropic からの接続は未確認。
