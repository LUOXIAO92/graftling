# Codex ホスト

Codex の Session を子エージェントのホストとして実行します（概要は [README](../../../README.ja.md) を参照してください）。

<a id="prerequisites"></a>
## 前提条件

- Python 3.12 以上を提供する [uv](https://docs.astral.sh/uv/)。
- インストールおよびログイン済みの Codex。graftling 側で最低バージョンの制限は設けていませんが、実機検証には `codex-cli` 0.164.0 を使用しており、以下に記載する挙動の一部はそのバージョンに基づいています。
- Windows では [Windows の前提条件](../windows.md#prerequisites)に従ってください。Codex のツールには対話型ログオンセッションが必要であり、Codex 内からは MCP ツール経由でのみ graftling に到達できます（[Windows の制限事項](../windows.md#known-limits)、Codex 0.172.0 で確認）。

<a id="install-graftling"></a>
## graftling のインストール

[README](../../../README.ja.md#install) の手順に従い、uv で graftling を 1 つインストールします（すべてのホストがこの単一のインストール環境を共有します）。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` は以降のコマンドで使う便宜上のシェル変数にすぎず、graftling 自身がこの変数を読むことはないため、永続的に設定しておく必要はありません。

<a id="distribution"></a>
## 導入方式

Codex 向けのプラグインはなく、Codex 本体へインストールするものもありません。ホストはインストール環境に含まれるコマンド（`"$AGENTS_PYTHON" -m graftling.codex.host`）として提供され、独自の Codex サービスと単一の親 Session を起動し、その Session に `subagents` ツール（`mcp__graftling__subagents`）を登録します。

そのため、すでにターミナルやアプリで開いている既存の Codex セッションへ後からアタッチすることは**できず**、実行中に親と対話することもできません。1 回のコマンド実行につき 1 つの指示を受け取り、続きの指示は `--resume` で渡します。

<a id="local-files"></a>
## ローカルファイル

プロジェクト内にファイルは自動生成されず、ユーザー自身で設定ファイルを 1 つ作成します。ホストのデータはデータルートに保持されます。データルートは `--directory` が渡されていればそのパス、なければ全ホスト共通の環境変数 `GRAFTLING_DATA_ROOT`（設定時）、どちらもなければ `<Session cwd>/.agents-control`（`Session cwd` は `adapter_request.session_parameters.cwd` の値）になります。これは同じプロジェクトに対する Claude Code・Pi・DSH ホストのデフォルトディレクトリと一致します。自動作成されるのはそのディレクトリ単体のみであり、存在しない・相対パス・ディレクトリ以外の `Session cwd` や相対パスの `GRAFTLING_DATA_ROOT` は、`--directory` と環境変数名を示したエラーで拒否されます。

<a id="minimal-configuration"></a>
## 最小設定

使用するモデルと絶対パスの作業ディレクトリを指定して `native-settings.json` を作成します。

```json
{
  "adapter_request": {
    "arguments": ["codex"],
    "worktree_path": "/absolute/work",
    "session_parameters": {
      "cwd": "/absolute/work",
      "model": "your-codex-model",
      "developerInstructions": "",
      "config": {
        "default_permissions": "work",
        "permissions": {
          "work": {"extends": ":workspace", "filesystem": {":workspace_roots": {".": "write"}}}
        }
      }
    }
  }
}
```

`session_parameters.config` には Codex 自身のプロバイダー・推論・ネットワーク設定も記述できます。トップレベルの `connection` オブジェクトで `runtime_home`、`base_url`、`api_key_env`（キーの値ではなく環境変数名）を設定することも可能です。別のレビュアーを設定で指定しない限り、承認は Codex 自身の `auto_review` が処理します。

接続やプリセット用の `config.yml` はデータルートに配置します。[設定](../configuration.md)を参照してください。

ホストは親エージェントに対してのみ、`developerInstructions` の末尾に短い注記を追記し、「このホストでは `subagents` で子を作成・制御すること」「Codex 固有の `spawn_agent` はユーザーが明示したときのために予約されていること」を伝えます。ユーザーが書いたテキストが先頭に置かれて子エージェントにもそのまま渡され、ネイティブツール自体が削除されることはありません。

<a id="run-it"></a>
## 実行方法

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data   # or omit for /absolute/work/.agents-control
"$AGENTS_PYTHON" -m graftling.codex.host \
  --settings native-settings.json \
  --output /absolute/agents-data/last-run.json \
  'Use only the MCP tool subagents, not spawn_agent. Make these tool calls one at a time, in this order. Where an argument says <agent from 1>, use the "agent" field returned by call 1.
1. {"action": "execute", "feature": "create", "arguments": {"runtime": "codex", "instruction": "Do not use any tool. Reply with exactly: PONG"}}
2. {"action": "execute", "feature": "wait", "arguments": {"agent": "<agent from 1>", "timeout_seconds": 240}}
A notice from agents may arrive at any time and changes nothing. Then reply with the answer of the child, and stop.'
```

| フラグ | 意味 |
| --- | --- |
| `--settings <file>` | 必須。上記の設定ファイルへのパス |
| `--directory <dir>` | 任意。データルートおよび親の保持状態ディレクトリ。`GRAFTLING_DATA_ROOT` より優先されます（通常は環境変数の利用を推奨） |
| `--output <file>` | 任意。実行結果ドキュメントを JSON として書き出します |
| `--resume` | 解決されたデータルート内に保持されている親 Session を継続します |
| `<instruction>` | 必須。親エージェントへの指示文 |

`--resume` なしで、すでに親 Session が存在するディレクトリを指定すると `session-exists` で拒否されます。同じディレクトリに対して 2 つ目のホストを起動すると `turn-running` で拒否されます。起動が拒否された場合はいずれも `{"error": {"code", "message"}}` を出力して終了コード `1` で終了します。

親エージェント自身がネイティブ承認を求めた場合、リクエストが stderr に `{"native_request": ...}` として出力され、ホストは stdin から JSON 応答を 1 件読み取ります。

> uv 単体インストールからの実機通し検証は未実施：上記手順はクリーン環境でそのまま動くよう記述されており、以前の検証では同じホストを実機の Codex 0.164.0 に対して実行しています。

<a id="see-that-it-worked"></a>
## 動作確認

- `--output` の `operations` に子に対する `create` と `wait` が記録され、stderr の最終行が `{"run_summary": {"agents_calls": 2, "native_subagents": 0}}` になります。親の最終メッセージだけでは判断できませんが、この 2 つが揃っていれば親が実際に `subagents` を使用したことを確認できます。
- stderr の先頭に `{"parent_session": ..., "source": "thread/start"}` が出力されます。
- 各やり取りが、指示送信時は `┌ <parent session> → <agent>`、子の応答時は `┌ <agent> → <parent session>` として stderr に出力されます。
- stdout の末尾に親の最終メッセージが出力され、終了ステータスが 0 になります。
- `--output` の `deliveries` に送信された各通知が列挙され、`stop_unconfirmed` が空リストになります。

**親の最終メッセージに何と書いてあっても、`operations: []` であればその実行中に親は `subagents` を一度も呼び出していません。** この場合、`run_summary` はその旨の注記とともに `agents_calls: 0` を報告します。その実行で親が「作成した」と主張する子エージェントは `subagents` の子ではなく、`status` にも現れず、graftling による承認も記録も行われていません。

stderr の `{"native_subagent": ...}` 行と `--output` の `native_subagents` エントリが対になって出ている場合、親が Codex 自身のサブエージェントを起動したことを意味します。意図的に使う場合（指示文に `Use spawn_agent to ...` と書くなど）もあるため、エラー扱いや終了ステータスの変更は行われません。なお、この行は Codex 0.164.0 のプロトコルスキーマ上の通知に由来しますが、ここでの実機実行ではまだ一度も送出されていないため、この行が出ていなくても `spawn_agent` が使われた可能性はあります——この行の有無ではなく、必ず `operations` を信頼してください。

モデルがどちらのツールを選ぶかは実機実行でのみ観測できます。上記の指示文とホストが追記する案内文によって `subagents` が明確な選択肢となっており、それらのリテラルな呼び出しが動作することはテストで確認されていますが、いずれもツールの選択を強制するものではありません。

また、`deliveries` が保証するのは通知が投入されたことだけであり、モデルがそれを読んだことではありません。親のターン終了後に到着した通知は保持され、次回の `--resume` 時に配信されます。

<a id="children-on-other-runtimes"></a>
## 他ランタイム上の子エージェント

設定ファイルのトップレベルに `runtimes` オブジェクトを追加します。エントリがないランタイムは `create` 時に `unsupported-runtime` で失敗します。すべての子エージェントは `adapter_request.worktree_path` 内で動作し、すべてのエントリはホスト起動時に検証されます。

```json
{
  "adapter_request": {
    "arguments": ["codex"],
    "worktree_path": "/absolute/work",
    "session_parameters": {
      "cwd": "/absolute/work",
      "model": "your-codex-model",
      "developerInstructions": "",
      "config": {
        "default_permissions": "work",
        "permissions": {
          "work": {"extends": ":workspace", "filesystem": {":workspace_roots": {".": "write"}}}
        }
      }
    }
  },
  "runtimes": {
    "claude": {"model": "claude-sonnet-5-5"},
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"},
    "pi": {
      "provider": "deepseek",
      "model": "deepseek-flash",
      "api_key_env": "DEEPSEEK_API_KEY",
      "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
      "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    }
  }
}
```

`claude` は [Claude ホストの `settings`](claude-code.md#minimal-configuration)と同じキーを受け付け、Claude Code 2.1.299 以降が必要です。`dsh` には `model` と `sandbox` が必須で、DSH 0.2.0-rc.2 以降が必要です。`pi` には `provider` と `model` に加え、[Pi 子エージェントに必要なツール](pi.md#what-a-pi-child-needs)が必要です。

**Pi の子エージェントを使うには `worktree_path` の外にデータルートを置く必要があります**（デフォルトの `<Session cwd>/.agents-control` は内部に入ってしまうため、`--directory` または `GRAFTLING_DATA_ROOT` で外側を指定します）。Pi の子エージェントにはデータルートの読み取りを禁止する必要がありますが、そのサンドボックスは読み取り可能なディレクトリ内部のパスだけを拒否できないため、内部にある構成はホスト起動時に `invalid-config` で拒否されます。

> 実機ホストでは未確認：このホスト配下での Pi 子エージェント（Claude および DSH 子エージェントは実機ホストで実行済みです）。

<a id="upgrade"></a>
## アップグレード

[README](../../../README.ja.md#install) に従って uv 環境をアップグレードします（タグなしインストールの場合は `uv tool upgrade graftling`）。生成ファイルはないため、再生成すべきものはありません。同じデータルートに対して `--resume` を渡せば親 Session をそのまま継続でき、子エージェントも引き続き `status` に表示されます。

<a id="limits"></a>
## 制限事項

- ヘッドレス親モデル：1 回の実行につき 1 つの指示を受け取る方式であり、開いている既存の Codex セッションへアタッチすることはできません。
- `auto_review` 下では、Codex が子エージェントの承認を自ら判定します。拒否またはレビュアーの失敗のみが親へ届き、親は 1 回の再試行を `accept` するか `decline` するかを応答できます（再試行も再び auto review を通ります。`accept` 経路はテストのみで検証済みです）。
- このホストでは `subagents` 呼び出しは逐次実行されます。
- graftling が停止を確認できなかったシャットダウンは、stderr に `{"error": {"code": "stop-unconfirmed", ...}}` として出力されるとともに `--output` の `stop_unconfirmed` に記録され、ホストは非ゼロで終了します（親の実行はすでに終わっているため親からは見えません）。例外で終了した実行では `--output` ファイルが書き出されないため、stderr の行のみが該当エージェントを示します。
- 再開されたターンの終了時点で未送信だった通知は、次の `--resume` まで待機します。
