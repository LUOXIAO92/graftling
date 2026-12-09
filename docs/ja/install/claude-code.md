# Claude Code ホスト

Claude Code の Session を子エージェントのホストとして実行します（概要は [README](../../../README.ja.md) を参照してください）。

<a id="prerequisites"></a>
## 前提条件

- Python 3.12 以上を提供する [uv](https://docs.astral.sh/uv/)。
- インストールおよびログイン済みの Claude Code 2.1.299 以降。これより古いバージョンは Claude 子エージェントの起動時に拒否されます（実機検証では 2.1.312 および 2.1.314 を使用しました）。
- Claude Code を起動するディレクトリ（Git リポジトリである必要はありません）。
- Windows では [Windows の前提条件](../windows.md#prerequisites)に従ってください。Windows では生成プラグインファイル経由でのみホストが動作し、Claude の子エージェントは拒否されます。

<a id="install-graftling"></a>
## graftling のインストール

[README](../../../README.ja.md#install) の手順に従い、uv で graftling を 1 つインストールします（すべてのホストがこの単一のインストール環境を共有します）。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` は以降のコマンドで使う便宜上のシェル変数にすぎず、graftling 自身がこの変数を読むことはありません。一方、マーケットプレイスプラグインは `GRAFTLING_PYTHON` を読み取るため、後述の手順 1 で設定が必要になります。

<a id="distribution"></a>
## 導入方式

上記のインストール環境に Claude Code ホストをアタッチする方法は 2 通りあります（1 プロジェクトにつきどちらか一方のみを使用してください）。

- **生成プラグインファイル：** [プラグインファイルの生成](#generate-the-plugin-files)で説明する `configuration --write` を実行し、`$AGENTS_PYTHON` を指す MCP サーバー設定とプラグインファイルをプロジェクト内に書き出します。他のホストガイドではこの方式を前提としています。
- **`graftling` マーケットプレイスプラグイン：** 次節で説明します。マーケットプレイスが graftling インストール環境内に同梱されているため、プラグインは Python パッケージと同じ場所から提供され、ホストが起動するまでプロジェクト内には何も書き込まれません。

公開マーケットプレイスには何も公開されておらず、リポジトリのソースチェックアウト自体もマーケットプレイスではありません。必ずインストール環境内に同梱されたマーケットプレイスを追加してください。

<a id="install-the-marketplace-plugin"></a>
## マーケットプレイスプラグインのインストール

ネイティブ Windows ではサポートされていません。プラグインのサーバーが起動に失敗し、セッション開始時にネイティブ Windows 非対応である旨と `configuration --write` の案内がトランスクリプト（プリントモードでは `ui_log` イベント）、`/agents-context`、および `.agents-control/host.log` の行に出力されます（[Windows の制限事項](../windows.md#claude-code-hosts-only-through-generated-plugin-files)）。Windows ではプラグインファイルを生成する方式を使用してください。

> 実機ホストで確認済みの範囲：プリントモード（`claude -p`）にて、ローカルチェックアウトからマーケットプレイスを追加し、プロジェクトスコープでプラグインをインストールし、シェルで `GRAFTLING_PYTHON` を export した構成で、プラグインが読み込まれ、ツールが Claude 子エージェントを作成し、`wait` が完了を返したことを確認済みです。Python が見つからない場合に `host.log` および `claude mcp list` の失敗サーバーとして表示されること、両方のホスト方式を同一プロジェクトにアタッチすると `host-busy` で拒否されることも確認しています。実機では未確認の項目：uv インストール環境からのマーケットプレイス追加、プラグイン下での対話型 Claude Code（`/agents-context` とその案内表示を含む）、および Session への通知プッシュ。未実行の項目：`settings.json` の `env` での `GRAFTLING_PYTHON` 指定、ユーザースコープ、およびアップグレード手順（テストではスタブを用いてホストとモジュールを検証済みです）。

1. Claude Code を起動するシェル、または `~/.claude/settings.json` の `env` 内で `GRAFTLING_PYTHON` を設定し、インストール環境の Python をプラグインに教えます（パスを表示するには `echo "$AGENTS_PYTHON"` を実行します）。

   ```json
   {"env": {"GRAFTLING_PYTHON": "/absolute/home/.local/share/uv/tools/graftling/bin/python"}}
   ```

   Claude Code はマーケットプレイスプラグインを独自にコピーして保持するため、プラグイン単体ではインストール環境の場所を特定できません。`GRAFTLING_PYTHON` が未設定の場合は `PATH` 上の `python3` を試しますが、これはその `python3` に開発チェックアウトがインストールされている場合にのみ動作します。`GRAFTLING_PYTHON` を設定すれば `python3` が試されることはありません。

2. インストール環境からマーケットプレイスを追加し、プラグインをインストールします。

   ```sh
   claude plugin marketplace add "$("$AGENTS_PYTHON" -c 'import graftling, pathlib; print(pathlib.Path(graftling.__file__).parent)')"
   claude plugin install graftling@graftling --scope project
   ```

   `--scope project` を付けると、このプロジェクトの `.claude/settings.json` でのみプラグインが有効になります。デフォルトのユーザースコープにすると、Claude Code を起動するすべてのディレクトリでホストが作られ `.agents-control/` ディレクトリが生成されます。

3. [起動方法](#start-it)に従ってプロジェクト内で Claude Code を起動します。プラグインの MCP サーバー名は `subagents` であり、Claude Code 上では `mcp__plugin_graftling_subagents__subagents` としてツールが公開されます。

初回起動時、ホストは `configuration --write` と同じ形式の `.agents-control/claude-host.json` を書き出します。`cwd` は Claude Code を起動したディレクトリ、`claude` にはこのマシンで見つかったすべての Claude Code 実行ファイルが記録され（[プラグインファイルの生成](#generate-the-plugin-files)と同じ探索。既存値があれば保持）、追加で設定した他のキーも再起動をまたいで維持されます。編集方法は[最小設定](#minimal-configuration)を参照してください。

**別のデータルートを使う場合。** データルートをプロジェクト外に置くには、Claude Code の起動環境で `GRAFTLING_DATA_ROOT` に絶対パスを設定します（シェルの `export GRAFTLING_DATA_ROOT=/abs/agents-data` や `.claude/settings.local.json` の `env` など）。この同じ環境変数で Codex・Pi・DSH ホストのデータルートも指定できます。設定すると、プラグインのホストは `claude-host.json`、`host.log`、およびその他すべての状態をそのディレクトリ内に保存し（`root` と `channel_file` も常にその内部に置かれます）、プロジェクト内に `.agents-control/` を作りません。相対パスや作成できないパスを指定すると、変数名を示したメッセージで拒否されます。1 つのディレクトリで同時に動かせる Claude Code ホストは 1 つだけであり、2 つ目は `host-busy` で失敗します。なお、後述の `configuration --write` で生成したファイルにはこの変数は適用されず、それぞれの `claude-host.json` 内の `root` が引き続き使われます。子エージェントにも `GRAFTLING_DATA_ROOT` は継承されますが、各子エージェントは所有者を指す `GRAFTLING_CONNECTION` を持つため、子のプラグインサーバーは何も書き込む前に拒否します。

`graftling` を import できる Python インタープリタが見つからない場合、プラグインはインストールと設定の手順を 3 箇所に報告します。`/mcp` では `plugin:graftling:subagents` が失敗と表示されてエラー出力に手順が示され、`.agents-control/host.log` の末尾には `graftling plugin: the subagents host did not start` で始まる行が記録され、`/agents-context` にも `graftling <version> at <python>` の代わりに同じ案内が表示されます。

**1 つのプロジェクトに両方が入っている場合。** プロジェクトの `.mcp.json` がすでに `configuration --write` 経由でホストを起動している場合、そちらのホストがプロジェクトを担当します。プラグイン側のホストは `host-busy` で拒否して競合を解消する 2 つの方法を示し（`/mcp`、`host.log`、およびプラグインツールのすべての呼び出しで確認できます）、プラグインのモジュールは非アクティブのまま待機します。なおモジュールが譲歩するのは、`GRAFTLING_CLAUDE_HOST_CONFIG` がこのプロジェクト（Session のディレクトリまたは親ディレクトリ）の `.agents-control/claude-host.json` を指している場合のみであり、別プロジェクトの Claude Code セッション内で開いたシェルから継承された値などは無視されます。必ず片方だけを残してください。このプロジェクトで `claude plugin disable graftling@graftling --scope local` を実行するか、あるいは `.mcp.json` の `graftling` サーバー・`.claude/settings.local.json` の 2 つの `GRAFTLING_CLAUDE_HOST_*` エントリ・`.claude/skills/agents-claude-host/` を削除します。

アップグレードするには、[README](../../../README.ja.md#install) に従って uv 環境を更新し（タグなしインストールの場合は `uv tool upgrade graftling`）、`claude plugin marketplace update graftling` と `claude plugin update graftling@graftling` を実行してから、新しい Claude Code プロセスを起動してください。

<a id="generate-the-plugin-files"></a>
## プラグインファイルの生成

```sh
PROJECT=/absolute/working-directory
"$AGENTS_PYTHON" -m graftling.claude.host configuration \
  --project "$PROJECT" --claude "$(command -v claude)" --write
```

`--claude` は、ホストを起動するプロセスとして受け入れる Claude Code 実行ファイルを指定します。複数受け入れる場合は繰り返し指定します。`--claude` を省略すると、見つかったものをすべて記録します：`PATH` 上の `claude`、`~/.local/bin/claude`、macOS では Claude Desktop App 内蔵の Claude Code の各コピー `~/Library/Application Support/Claude/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude`。1 つも見つからない場合は停止し、`--claude` の指定を求めます。実行ファイルが 1 つなら文字列、複数ならリストとして記録されます。Desktop App の更新で Claude Code が新しい `<slot>` に移っても再設定は不要です。同じ `claude-code-fixed` ディレクトリ内の別スロットにある同じバイナリは受け入れられます。

`--write` を付けない場合、書き込む予定の内容を表示するだけです。`--write` を付けると、書き込んだパスの一覧を表示して以下を作成します。

| プロジェクト配下のパス | 内容 |
| --- | --- |
| `.mcp.json` | インストール環境の Python（`$AGENTS_PYTHON`）を使う `graftling` MCP サーバーを設定 |
| `.agents-control/claude-host.json` | ホスト設定ファイル |
| `.claude/settings.local.json` | プラグインにこの Python とホスト設定の場所を伝える 2 つの `env` エントリ |
| `.claude/skills/agents-claude-host/` | マニフェスト、フック、および `host_context.mjs` を格納するプラグインディレクトリ |

設定済みのプロジェクトで再実行すると、このコマンドが管理する項目（`graftling` サーバーの `command` と `args`、2 つの `env` エントリ、ホスト設定内の `cwd` と `claude`、およびプラグインファイル）のみが更新されます。それ以外——`graftling` サーバー上の追加キー（`env` など）、他の MCP サーバー、ホスト設定内の `root`・`channel_file`・`settings`・`runtimes`——はすべてそのまま保たれます。唯一の例外は `graftling.claude.host` を指す旧名の `agents` サーバーであり、モデルに 2 組のツールが見えないよう削除されます（別の場所を指す `agents` サーバーは保持されます）。`--write` なしのドライラン出力でも、保持される `root` と `channel_file` の値がそのまま表示されます。

プロジェクトを移動した場合、旧ディレクトリ配下にあった `root` や `channel_file` のパスは新ディレクトリ配下の同じ相対位置へ移され、旧ディレクトリの外を指していたパスはそのまま維持されます。

既存の JSON ファイルがパースできないか JSON オブジェクトでない場合、コマンドは該当ファイル名を示して中断し、何も書き込みません。先にそのファイルを修正または削除してください。

<a id="minimal-configuration"></a>
## 最小設定

生成されたファイルのままで、すぐに Claude の子エージェントを起動できます。

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {}
}
```

`settings` は、`create` で個別指定しない限りすべての Claude 子エージェントに適用されます。キーはすべて任意です：`model`（デフォルト `claude-opus-5-5`）、`reasoning_effort`、`runtime_home`、`instructions`、`read_paths`、`worktree_access`（デフォルト `write`）、`permission_mode`（デフォルト `auto`、または `default`）、`base_url`、および `api_key_env`（キーの値ではなく環境変数名）。

ここ、または Claude 接続で `base_url` を指定する場合は `api_key_env` が必須です。指定がないと、個人の Claude 認証情報（環境変数、キーチェーン、`.credentials.json`）でそのエンドポイントへログインしてしまうのを防ぐため、子エージェントの起動前に `invalid-config` で失敗します。`api_key_env` を設定すると、子エージェントはそのキーのみを使って `base_url` へ接続し、`env` や `apiKeyHelper` から別の認証情報が混入しないようユーザー・プロジェクト・ローカルの Claude 設定ファイルを除外して起動します（[`base_url` を持つ Claude 接続](../configuration.md#claude-connections-with-base_url)）。`base_url` がなければ何も変わりません。

接続やプリセット用の `config.yml` はデータルート（`.agents-control/config.yml`）に配置します。[設定](../configuration.md)を参照してください。

<a id="start-it"></a>
## 起動方法

```sh
cd "$PROJECT"
claude
```

設定に記録された（`claude`）Claude Code を起動し、Claude Code のフォルダ信頼（folder trust）およびプロジェクト MCP サーバーの確認プロンプトを承認します。必ずこのプロジェクトディレクトリ直下で Claude Code を起動または再開してください。サブディレクトリからの起動は拒否され、別の場所からではこのプロジェクトの `.mcp.json` が読み込まれません。

プリントモード（`claude -p`）でもフォルダの信頼が必要です。未信頼のフォルダでは、Claude Code 2.1.314 は生成プラグインを読み込まない一方で `graftling` サーバーには接続してツールを公開するため、すべての呼び出しが `authority-denied` で失敗します。このエラーは「Claude Code が graftling のプラグインを読み込んでいないこと」「フォルダ信頼の承認後にのみプロジェクトプラグインが読み込まれること（および承認方法）」を説明し、`host.log` に 1 度だけ `subagents-call refused: ...` を記録します。Claude Code 2.1.314 のプリントモードでの実機観測：macOS ではフォルダ信頼後にのみ生成プラグインが読み込まれ、Windows Server 2022 でも信頼が記録されるまで未信頼フォルダ内の全呼び出しが上記のとおり失敗しました。これらの実行では Claude Code の `.claude.json` にプロジェクトの `hasTrustDialogAccepted` として信頼が記録されました（対話型の信頼ダイアログも同じキーを記録するかは推測です）。

> uv 単体インストールからの実機通し検証は未実施：上記手順はクリーン環境でそのまま動くよう記述されており、以前の検証では同じホストを実機の Claude Code に対して実行しています。

<a id="see-that-it-worked"></a>
## 動作確認

- Session 内で `/agents-context` を実行すると、モデルターンを発生させずに現在の Session、`MCP subagents registered`、および通知プッシュの状態が表示されます。`/mcp` には `graftling` が表示され、モデルは `mcp__graftling__subagents` ツールを呼び出します。
- モデルに対し、（Claude Code 自身の Task サブエージェントではなく）`subagents` ツールを使って 1 単語だけ答える Claude 子エージェントを作成し、`wait` するよう指示します。結果に `state: standby` と `last_result.outcome: completed` が表示されます。
- Claude Code 2.1.314 以降では、モデルが送った各メッセージが Markdown 描画付きの `subagents → <child>` 行として、子の応答が `<child> · replied` としてトランスクリプトに表示されます。プッシュされた通知は送信元とイベント名が太字、本文が Markdown、補足事実（実行番号、結果、リクエスト ID、トークン）が控えめな行で表示されます（それ以前のバージョンでは同じやり取りが `graftling:` ログ行として表示されます）。
- 終了後、`.agents-control/host.log` の末尾に `subagents host recorded its children stopped.` が記録されます。この行がない場合、ホストが停止を確認できなかったか、完了前に強制終了されたか、あるいは以前のホストが起動したエージェントのランタイムがまだ動いています（直前の行に対象が記録されます）。DSH の子エージェントを抱えたままホストが強制終了された場合は、最大約 15 秒後に DSH ウォッチャーの行が子のプロセスグループを停止できたかどうかを報告します。

すべての `subagents` 呼び出しが `host-unavailable` を返す場合、ホストが起動を拒否しています。`.agents-control/host.log` に 1 行の JSON として理由が記録されているため、`did not start` を検索して原因を解消し、Claude Code を再起動してください。

<a id="children-on-other-runtimes"></a>
## 他ランタイム上の子エージェント

`settings` と並べて `runtimes` オブジェクトを追加します。エントリがないランタイムは `create` 時に `unsupported-runtime` で失敗し、すべてのエントリはホスト起動時に検証されます。

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
    "codex": {
      "adapter_request": {
        "arguments": ["codex"],
        "worktree_path": "/absolute/working-directory",
        "session_parameters": {
          "cwd": "/absolute/working-directory",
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
    },
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"}
  }
}
```

`codex` には [`graftling.codex.host --settings`](codex.md) が読み取る JSON 形式を指定します。`dsh` には `model` と `sandbox`（`read-only` または `workspace-write`）が必須であり、DSH 0.2.0-rc.2 以降が必要です。

Pi の子エージェントを有効化する前に、[Pi 子エージェントに必要なツール](pi.md#what-a-pi-child-needs)をインストールしてください。Pi のエントリには `provider` と `model` が必須であり、`executable` のデフォルトはホストの `PATH` 上の `pi` です。

```json
{
  "root": "/absolute/agents-data",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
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

**Pi の子エージェントを使うには `root` をプロジェクト外に置く必要があります。** Pi の子エージェントにはデータルートの読み取りを禁止する必要がありますが、そのサンドボックスは読み取り可能なディレクトリ内部の一部パスだけを拒否できないため、プロジェクト内の `root` はホスト起動時に `invalid-config` で拒否されます。上の例のように `root` をプロジェクト外に設定し、既存の `control/`・`native/`・`sessions/` ディレクトリがあれば `config.yml` と一緒にそこへ移動してください（`channel_file` と `host.log` はプロジェクト内に残せます）。

> 実機ホストでは未確認：このホスト配下での Pi および DSH 子エージェント（Codex 子エージェントは実機ホストで実行済みです）。

<a id="upgrade"></a>
## アップグレード

1. [README](../../../README.ja.md#install) に従って uv 環境をアップグレードします（タグなしインストールの場合は `uv tool upgrade graftling`）。
2. `configuration --write` を再実行します。**この手順は必須です：** 旧バージョンのプラグインファイルは通知の確認応答を行わないため、ホストプロセスを起動するたびにプッシュ済み通知が再送されてしまいます。
3. 新しい Claude Code プロセスを起動します。

<a id="limits"></a>
## 制限事項

- 通知プッシュにはプロンプト送信機構が必要です。プリントモード（`claude -p`）では、次の `subagents` 結果の `main_notices` としてのみ通知が届きます。
- ホストは `subagents` 呼び出しを並行処理するため、長い `wait` の実行中に Claude Code が送った後続の呼び出しがホスト側でブロックされることはありません。ただし 1 つのターン内では、Claude Code は長時間のツール呼び出しをバックグラウンドへ移すまで（2.1.314 での観測では最大 120 秒、プリントモードでは並行動作なし）1 件ずつ順番に実行します。キャンセルされた呼び出しに応答は返りません。
- まったく同一の並行呼び出し 2 件は 1 つの紐づけを共有するため、2 件目は再試行可能な拒否を受け取ります。
- graftling が停止を確認できなかったケースは、すでに Session が閉じているため `host.log` にのみ記録されます。次のホスト上で `status` から子の状態を確認してください。Claude Code がホストを途中強制終了した場合、後のホストプロセスが起動するまで子エージェントが通知なしに `running` のまま残ることがあります。
- 1 つのプロジェクトで同時に実行できるホストは 1 つだけです。2 つ目の起動は上記と同様に拒否されます。
