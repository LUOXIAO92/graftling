# Google Antigravity ホスト

Antigravity CLI（`agy`）、Antigravity 2.0 デスクトップアプリ、または Antigravity IDE を通じて、対話型の Google Antigravity 会話を子エージェントのホストとして実行します（概要は [README](../../../README.ja.md) を参照してください）。

**対応状況。** Antigravity の公開ドキュメントにあるワークスペースプラグイン仕様に沿って実装されており、macOS 上の対話型 `agy` CLI セッションで実機実行を確認済みです（呼び出しの処理、Claude の子エージェント、通知、およびネイティブサブエージェントの拒否）。`agy` の実際の挙動がドキュメントと異なる箇所については、本ガイドでは実機で観測された `agy` の挙動を記載しています（[プラグイン仕様](#plugin-contract)）。2.0 デスクトップアプリおよび IDE も同じプラグインファイルを使用しますが、いずれのマシンでも未試行です。

**graftling が起動するもの。** ホストとして動作する際、graftling が実行する Antigravity コマンドは、すでに担当している会話に対する `agentapi send-message` のみです（[通知](#notices)）。また、このホスト自身・Claude Code・Codex・Pi・DSH のいずれのホストからでも、管理対象の `antigravity` 子エージェント（それぞれ改変なしの公式 `agy acp`）を実行できます（[子エージェントとしての Antigravity](#antigravity-as-a-child-agy-acp)）。graftling が `agy -p`、`agentapi new-conversation`、または SDK を実行することは一切なく、`agy` のログイン情報を読み取ったりコピー・転送したりすることも決してありません。

<a id="prerequisites"></a>
## 前提条件

- Python 3.12 以上を提供する [uv](https://docs.astral.sh/uv/)。
- Google の公式手順に従ってインストールおよびサインイン済みの Antigravity。
- Antigravity で開くプロジェクトディレクトリ（Git リポジトリである必要はありません）。

<a id="install-graftling"></a>
## graftling のインストール

[README](../../../README.ja.md#install) の手順に従い、uv で graftling を 1 つインストールします。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

<a id="generate-the-plugin-files"></a>
## プラグインファイルの生成

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project          # preview
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project --write  # write
```

`--write` を付けない場合、ディスクには書き込まずに出力予定の全ファイル内容を表示します。`--write` を付けると、以下のファイルを作成します。

| ファイル | 格納される内容 |
| --- | --- |
| `<project>/.agents/plugins/graftling/plugin.json` | プラグインの `name`（`graftling`）と `description` |
| `<project>/.agents/plugins/graftling/mcp_config.json` | stdio MCP サーバー `graftling`：この Python で `-P -m graftling.antigravity.host serve --config <host configuration>` を実行し、`cwd` をプロジェクトに設定し、`tools.subagents.eager: true` を有効化 |
| `<project>/.agents/plugins/graftling/hooks.json` | フックグループ `graftling`：`SessionStart`、`PreInvocation`、`PreToolUse`、`PostToolUse`、`Stop` の各イベントで `python -P -m graftling.antigravity.hook --config <host configuration> <event>` を呼び出す定義 |
| `<project>/.agents-control/antigravity-host.json` | ホスト設定：`root`、`cwd`、`channel_file`、`settings`、および任意の `runtimes` |
| `<project>/.agents/plugins/graftling/register_agentapi.py` | フックが会話に対して実行を依頼する、標準ライブラリのみで動作する `agentapi` 登録スクリプト（[agentapi の取得](#getting-agentapi)）。`--no-sidecar` 指定時にも書き出されます |
| `~/.gemini/config/sidecars/graftling-<16 hex digits>/sidecar.json` | 管理対象 Sidecar：`command`（この Python）、`args`（`-P -m graftling.antigravity.host sidecar --project <absolute project>`）、`restart_policy: "on-failure"`、および `description` のみを保持。Antigravity がそのフォルダ内で実行します（[通知](#notices)） |
| `~/.gemini/config/config.json` | `"sidecars": {"graftling-<16 hex digits>": {"enabled": true}}` をファイルへマージ。他のすべての設定や Sidecar はそのまま保持されます |

Sidecar の ID はプロジェクトの絶対パスから導出されるため、プロジェクトごとに固有の ID となります。`--gemini-config-dir <dir>` を渡すと 2 つの Sidecar ファイルを `~/.gemini/config` の代わりに `<dir>`（コマンド実行時に解決）へ配置し、`--no-sidecar` を渡すとどちらも書き出しません（Antigravity の設定を一切変更したくない一時プロジェクトなどで使用します）。`config.json` の中身が JSON オブジェクトでない場合や、`sidecars` が JSON オブジェクトでない場合は何も書き込まれません。後から Sidecar だけを取り除くには（プラグインファイルは残ります）、以下を実行します。

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host uninstall --project /path/to/project  # same --gemini-config-dir, if you used one
```

このコマンドは該当プロジェクトの `sidecar.json`（他にファイルがなければディレクトリごと）と `config.json` のエントリのみを削除し、変更したパスを表示します（再実行しても何も変更しません）。Windows では Sidecar は書き出されません（[Windows](#windows)）。

`configuration --write` を再実行すると、graftling が管理する項目のみが更新され、それ以外——既存の `root`・`channel_file`・`settings`・`runtimes`、`mcp_config.json` 内の他サーバー、`hooks.json` 内の他フックグループ、任意の階層のその他のキー——はすべてそのまま保たれます。既存ファイルの中身が JSON オブジェクトでない場合は、何も書き込まずに該当ファイル名を示して中断します。プロジェクトを移動したり graftling を再インストールしたりした後は、再実行してください。

**データルート。** `configuration --write` の実行時に `GRAFTLING_DATA_ROOT` に絶対パスが設定されていると、`antigravity-host.json` と `host.log` がそのディレクトリに配置され、そのディレクトリ自体が `root` となってチャネルも保持します。未設定の場合は `<project>/.agents-control` がデフォルトになります（[`PUBLIC_API.md`](../../../PUBLIC_API.md) セクション 1.1）。生成後、サーバーは設定ファイルのみを読み取ります。

**子エージェントの設定。** `settings` は Claude Code ホストと同じキーを使って Claude 子エージェントを設定します（[Claude Code](claude-code.md#minimal-configuration)）。`runtimes` は Claude Code ホストの `claude-host.json` と同様に、`codex`・`dsh`・`pi` を各ドライバー設定にマッピングします（エントリがないランタイムはドライバーを持たず、Claude 子エージェントのみエントリなしで動作します）。接続やプリセット用の `config.yml` はデータルートに配置します（[設定](../configuration.md)）。

<a id="start-it"></a>
## 起動方法

1. Antigravity でプロジェクトを開きます（CLI の場合は、プロジェクトディレクトリ内で自分自身で `agy` を起動します）。
2. Antigravity から確認を求められたら、ワークスペースを信頼（trust）します。Antigravity のドキュメントによればワークスペースプラグインのフックは信頼済みワークスペースでのみ動作し、CLI はこれを `trustedWorkspaces` 設定に記録します（未信頼のワークスペースは未試行です）。
3. `graftling` プラグインが有効になっていることを確認します（CLI では `/plugin`、アプリでは *Customizations > Installed* から確認できます）。

モデルからは `mcp_graftling_graftling_subagents`（Antigravity はプラグインのサーバーを `<plugin>_<server>` と命名し、`agy` CLI 上では `McpGraftlingGraftlingSubagents` と表示されます）として見えるか、または Antigravity の `call_mcp_tool`（`ServerName` に `graftling_graftling`、`ToolName` に `subagents` を指定）経由で呼び出されます。フックは別サーバー上の `subagents` ツールには一切干渉せず、上記いずれの形式の呼び出しも紐づけます（実機セッションで観測されたのは eager 形式のみです）。

<a id="how-a-call-is-verified"></a>
## 呼び出しの検証方法

- MCP サーバーは Antigravity が起動します。生存している親プロセスがない場合、管理対象の子エージェント内（`GRAFTLING_CONNECTION`、`GRAPHTRAJ_CLI_CONNECTION`、または graftling のメンバー実行マーカーがある状態）やモデルのツール呼び出し内で動いている場合、作業ディレクトリが設定された `cwd` と異なる場合、あるいは別のホストがすでにプロジェクトを担当している場合（`host-busy`）、サーバーは処理の提供を拒否し、すべての呼び出しにその理由を返します。正常起動時は自身を起動した親プロセスを記録します（`agy` CLI では MCP サーバーも各フックコマンドも `agy` プロセスの直接の子プロセスになります）。
- 各フックコマンドはローカルチャネル経由でサーバーと通信します。サーバーがフックを受け付けるのは、同じ生存中の Antigravity プロセスから起動されたプロセスに限られます。サーバー自身の配下プロセス（子エージェントやそのツールなど）からは一切受け付けず、さらに macOS と Linux では自身または Antigravity に至る祖先プロセスの環境変数に `tool` フィールド付きの `ANTIGRAVITY_SOURCE_METADATA` があるプロセス（`run_command` などのモデルのツール呼び出し）からも決して受け付けません。フックコマンド側でも全プラットフォームで同様の自己拒否を行います。
- `PreToolUse` がその `conversationId` に対してツールと引数の完全一致で呼び出しを事前登録し、MCP の `tools/call` がそれを 1 度だけ消費し、`PostToolUse` がクローズし、`SessionStart` と `Stop` が未消費の残骸を破棄します（`agy` は各ターンの呼び出し完了後に毎回 `Stop` を発火します）。並行する呼び出しもそれぞれ自身の登録のみを片付けます。フックによる事前登録がない呼び出しはすべて `authority-denied` で拒否されます。
- `agy` はすべてのツール呼び出しのフック `args` に `toolSummary` 文字列を付加しますが、MCP の `tools/call` 引数には含まれません。これは Antigravity 固有のフィールドであるため、graftling は引数照合の前に `toolSummary` を除外し、機能本体へ渡らないよう MCP リクエストからも除去します。それ以外のすべての引数は厳密に一致しなければなりません。
- ホストが担当する会話は 1 つだけです。ユーザーのプロンプト（空でない `lastUserInput`）を伴う `SessionStart` または `PreToolUse` が最初に到達した会話が対象となります。`agy` はサーバー起動の途上——ホストが待受を開始する前——に最初の `SessionStart` を走らせることがあるため、そのフックがチャネルを見つけられなかった場合は、プロンプト付きの最初の `PreToolUse` が会話をバインドします。それ以外のすべての会話からの呼び出しは（まだどの会話もバインドされていない間のプロンプトなし呼び出しも含め）、理由付きで `PreToolUse` にて拒否（`decision: "deny"`）されます。
- これにより Antigravity 自身のサブエージェント（`invoke_subagent`、`/swarm`）も遮断されます。実機の `agy` セッションでは、サブエージェントは同じ `agy` プロセス内の別会話として同じフック入力キーで動作し、すべてのフックで `lastUserInput` が空かつ親マーカーなしでした。フック入力に `conversationId` と異なる `rootConversationId` や `parentConversationId` が含まれるサブエージェントも同様に拒否されます。
- **制限事項。** 同じ `agy` プロセス内でユーザー自身が開いた 2 つ目の会話も拒否されます。一度 `agy` を終了し、プロジェクトフォルダ内で再起動してください（バインディングはホスト＝`agy` プロセスが生きている間持続します）。
- 検証成功時、ホストが `decision` を省略した場合は `PreToolUse` が `allow` を返してユーザー自身の承認ルールをそのまま維持し、認証済みホストが `allow`・`deny`・`ask`・`force_ask` のいずれかの `decision` を返した場合はその決定をそのまま転送します（空でない文字列の `reason` がある場合は併せて返します）。`auto_approve` を返すことは決してなく、対象外の `decision`、オブジェクト以外の応答、または文字列でない `reason` はすべてフェイルクローズで `deny` を返し、標準エラー出力に生の値を含まない診断行を 1 行出力します。

<a id="notices"></a>
## 通知

子エージェントの完了や承認リクエストは、次のうち最初に成立した経路で担当の会話へ 1 度だけ届きます。

- `wait` が返し、`status` が表示します。
- ホストが次に実行する `subagents` の結果が、未処理の通知をすべて `main_notices` として運びます（呼び出しが成功したかエラーを返したかを問いません。実機の `agy` セッションで拒否された `create` でも確認済みです）。実行前に拒否された呼び出しには付与されません。呼び出しがキャンセルされた場合やクライアントが切断された場合、通知は未処理状態へ戻ります。
- 会話がアイドル状態——ターンが終了し（`Stop`）、準備中または実行中の呼び出しがない状態——になると、ホストは `agentapi send-message <conversationId> <notices>` で未処理の通知をプッシュします（これによりモデルターンが開始される設計ですが、実機セッションではまだ未観測です）。ターン中に届いた通知は、そのターンの `Stop` 後に 1 通のメッセージにまとめられます。

プッシュ先はホストが担当する会話のみであり、バインド前やネイティブサブエージェント・他の会話へ送られることはなく、ホストが停止処理に入った後は新規プッシュも開始されません。Antigravity が `ANTIGRAVITY_*` 環境変数付きでサーバーを起動した場合、ホストはこのコマンド専用にそれらと `PATH` を保持します（子エージェントには一切渡りません）。`ANTIGRAVITY_AGENTAPI_EXE` がファイルを指していればそれを実行し、そうでなければその `PATH` 上の `agentapi` を実行します（実機の `agy` が設定するようにそのファイル自体が `agy` CLI である場合、実行コマンドは `agy agentapi send-message` になります）。終了コード 0 のときのみ配信済みと記録されます。`agentapi` が見つからない、30 秒を超える、または非ゼロ終了した場合、通知は未処理状態へ戻され、`host.log` に理由のみ（変数の値は決して含みません）を記した `subagents-notice push failed` 行が 1 行出力され、以降の `wait`・`status`・`main_notices`・次回プッシュで届きます。失敗したプッシュが単独で再試行されることはありません。

<a id="getting-agentapi"></a>
### agentapi の取得

実機の `agy` CLI は `ANTIGRAVITY_*` 環境変数も `PATH` 上の `agentapi` もない状態でサーバーを起動します。そのためホストは `agentapi` なしで起動し、以下の 2 つの方法のいずれかでメモリ上に受け取るまでは通知の引き取りも失敗ログの出力も行いません。

1. **管理対象 Sidecar**（メイン経路）。`configuration --write` が有効化した Sidecar を Antigravity が `agentapi` と関連変数付きで起動します。Sidecar は毎秒プロジェクトのチャネルファイルを確認し、利用可能な `agentapi` を持たない新しい稼働中ホストに対して登録を行います。親である Antigravity の終了時または `SIGTERM` で終了し、子プロセスの起動・ソケットのオープン・会話の作成はいずれも一切行いません。ホストがすでに有効な `agentapi` を保持している場合はそれを維持し、同一ホストの生存中に古くなった値を差し替えることはありません（[ハンドシェイクの制限事項](#limits-of-the-handshake)を参照）。
2. **会話内での 1 回のコマンド実行**（`--no-sidecar` 指定時などのフォールバック）。ホストが利用可能な `agentapi` を持っていない間、担当会話の `SessionStart` および `PreInvocation` フックが 1 会話につき 1 度だけ `{"injectSteps": [{"systemMessage": {"systemMessage": ...}}]}` を返し、標準サンドボックス内の `run_command` で `/usr/bin/python3 -I <project>/.agents/plugins/graftling/register_agentapi.py --config <host configuration>`（`/usr/bin/python3` がない環境では `PATH` 上の `python3`、なければ graftling の Python）を実行するようモデルに依頼します。標準サンドボックスはワークスペース外へリンクする仮想環境の Python 実行を拒否することがありますが、標準ライブラリ以外を必要としないこのスクリプトに対するシステム Python の実行は許可され、`"$AGENTS_PYTHON" -m graftling.antigravity.host register-agentapi --project <project>` と同じハンドシェイクを行います。ネイティブサブエージェント、別の会話、すでに依頼済みの会話、およびホストが `agentapi` を取得した後のすべての会話には `{}` が返されます。会話のシェルからユーザー自身がこのコマンドを実行することもでき、保持中の値を上書きするため古くなった値の更新にも使えます。

いずれの経路も、ホストが稼働中にチャネルファイルの横に保持する 3 つのエントリ（`channel.json.agentapi-lock`、`-in`、`-out`、モード 0600、停止時に削除）——カーネル空間のみでデータを受け渡す 2 本の FIFO と空のロックファイル 1 つ——を通じて変数を引き渡します。これらは `channel_file` に追従するため、`GRAFTLING_DATA_ROOT` 設定時はデータルート内に置かれます。macOS Seatbelt の標準サンドボックスはソケットを拒否する一方でワークスペースと `/tmp` 内の FIFO は許可するため、ソケットは使用しません。通常ファイルにもログ行にも変数の値は一切残らず、呼び出し側は書き込み前に開いた各エントリ（種別、所有者、モード 0600）を検証します。

呼び出し側はリクエスト内容の SHA-256 から導出したロックファイル上の 1 バイトをロックし、ホストはカーネルから取得したそのロックの所有者を呼び出し元とみなすため、別の呼び出し元のバイト位置を知ったプロセスが別リクエストをそのプロセスに紐づけさせることはできません。そのうえでホストが受理するのは以下の条件をすべて満たす場合のみです。

- ホストを起動した Antigravity プロセス配下で起動された呼び出し元であり、かつホスト自身の配下（子エージェントやそのツール）ではないこと。
- 呼び出し元が会話（`ANTIGRAVITY_CONVERSATION_ID`）を名乗っている場合、ホストが担当する会話と一致すること（これは正直な呼び出し元に対するガードであり、コマンド側で変数を外せば Sidecar と同様に扱われます）。
- ホストがサンドボックス外で実行するため、サンドボックス内のプロセスが設置・改ざんできなかった `agentapi`（`ANTIGRAVITY_AGENTAPI_EXE` で指定されたもの、または引き渡された `PATH` 上で見つかったもの）であること。具体的には、通常ファイルであり、ファイル自身とそのディレクトリがユーザー本人または root 所有でグループ・他者の書き込み権限がなく、かつプロジェクト内・データルート内・一時ディレクトリ（`$TMPDIR`、`/tmp`、`/var/tmp`）内にないこと。この検証は毎回のプッシュ直前にも繰り返されます。

引き渡されるのは `ANTIGRAVITY_*` と `PATH` であり、呼び出し元の `ANTIGRAVITY_CONVERSATION_ID` と `ANTIGRAVITY_SOURCE_METADATA` は除外されます。取得でき次第、会話がアイドル状態のときに未処理分が即座にプッシュされます。シェルに `agentapi`・`ANTIGRAVITY_LS_ADDRESS`・`ANTIGRAVITY_CSRF_TOKEN` がない場合、ホストが稼働していない場合、ホストが拒否した場合、システムがレコードロックを拒否した場合（サンドボックスで起こり得ます）、またはその他のシステムコールが失敗した場合、`register-agentapi` はトレースバックも変数値も出さず問題のみを示す 1 行を出力して非ゼロ終了し、`host.log` にも試行ごとに 1 行記録されます。Sidecar はこの種の失敗を 1 度だけログに記録し、次回のチェックで再試行します。

<a id="limits-of-the-handshake"></a>
### ハンドシェイクの制限事項

- すべてのサンドボックスの外で動作する同一ユーザーのプロセスは、モード 0600 のエントリを開くことができます。リクエスト行が FIFO を通過する瞬間にそれを読み取ってトークンを得ることも理論上可能ですが、そのようなプロセスはそもそも Antigravity 本体プロセスの環境変数を直接読むことも可能です。
- 同一 Antigravity プロセス内の会話（ネイティブサブエージェントを含む）で動くモデルコマンドは、`ANTIGRAVITY_CONVERSATION_ID` を外すことで登録を行えます。ただし指定できる `agentapi` は、ワークスペースおよび一時ディレクトリの外にあり、本人または root 所有で他者が書き込めないものに限定されます。
- Sidecar はホストが保持する有効な `agentapi` を上書きしません。ホスト生存中に Antigravity がアドレスやトークンを変更した場合、プッシュは失敗して他の経路で通知が届く状態になりますが、会話内で `register-agentapi` を実行すれば新しい値に置き換わります。
- データルートがワークスペースおよび `/tmp` の外にある場合、標準サンドボックスがそこにあるハンドシェイク用エントリへのアクセスを拒否することがあります。

これらはすべてスタブプロセスでのみ実行・検証されています（[プラグイン仕様](#plugin-contract)）。

<a id="stop-it"></a>
## 停止処理

Antigravity がサーバーの標準入力を閉じるか `SIGINT` / `SIGTERM` で終了させると、ホストはハンドシェイク用エントリを削除して通知プッシュを止め、実行中のすべての子エージェントを 10 秒以内に停止させ、その結果を次回起動時まで保持して `host.log` に停止を記録します。

<a id="refusals"></a>
## 拒否される設定・操作

- いかなる子ランタイム、子 MCP サーバー、および Codex ツールシェルも `ANTIGRAVITY_*` 環境変数を受け取ることはありません（[`PUBLIC_API.md`](../../../PUBLIC_API.md) セクション 3.1）。これには `antigravity` の子エージェント自身も含まれます。
- `config.yml` 内の `antigravity` 接続に `home`、`provider`、`base_url`、または `api_key_env` を設定すると、`create` 時に拒否されます（`invalid-config`）。`agy` は自身のログインとエンドポイントで動作し、graftling がそれを読み取ったり置き換えたりすることはないためです。
- `antigravity` の `create` で、`model` ID にすでに含まれている思考レベルと矛盾する `reasoning_effort`（例：`gemini-4-neon-high` に対して `low`）を指定すると拒否されます（`invalid-reasoning-effort`）。

<a id="antigravity-as-a-child-agy-acp"></a>
## 子エージェントとしての Antigravity（agy acp）

どのホストからでも、`create` に `"runtime": "antigravity"` を渡すことで管理対象の Antigravity 子エージェントを実行できます。各実行は独立したプロセスツリーと子エージェントの作業ディレクトリで公式の `agy acp --stdio`（stdio 上の Agent Client Protocol）を起動し、`agy` 自身のエージェントループとログインで動作します。

**対応状況。** スタブテストによる検証済み範囲：`create`、`models`、複数ターン、`session/load` 経由の `send` と `resume`、子専用の MCP チャネルとそのカーネル PID チェック、親またはレビュアーによる権限リクエスト応答、`interrupt`、`retire`、および Session v5 アーカイブ。スタブは、独立したプロトコル調査用クライアント（graftling のドライバーではなく `tests/agy_acp_probe/steps.zsh`）に対して実機の `agy acp --stdio`（1.5.20、macOS）が示した挙動に合わせて作られており、graftling 管理下の子エージェントを実機の `agy acp` 上で動かした実績はまだありません。その実機 `agy acp` で観測された挙動は以下のとおりです。

- `initialize` に対して `loadSession: true`・`mcpCapabilities` なしで応答しつつ、`session/new` に渡された stdio MCP サーバーを指定された環境変数付きで自身の子プロセスとして起動した（そのため子のチャネルは graftling のカーネル PID チェックを通過します）。
- `session/new` で各モデル ID に思考レベルを含めたモデル一覧を返し、`session/set_model` で切り替えられたほか、`thought_level` オプションとして思考レベル単体も提供した。
- シェルコマンドおよび MCP ツール呼び出しの前に `allow` と `deny` の選択肢付きで `session/request_permission` を要求した。`--sandbox` 指定時はまずコマンド自体の許可を求め、サンドボックス内で実行した後、サンドボックス外実行（`BypassSandbox`）について再度許可を求めた。
- `session/cancel` から 0.01 秒以内に（保留中の権限リクエストがある状態でも）プロンプトを `cancelled` で終了し、同じ Session で次のプロンプトを受け付けた。
- トークン使用量は `session/prompt` の結果でのみ報告され、入力トークンとキャッシュ読み取りトークンは重複なく分離されていた（更新イベント側にはモデル名は含まれませんでした）。
- 新しいプロセスでの `session/load` に対して会話をリプレイし、そのまま継続できた。

`agy` は自身のデータディレクトリ（`~/.gemini/antigravity-cli`）への書き込み権限を必要とします。そこへの書き込みを許可しない OS サンドボックス下でホストが動いている場合、`session/new` が拒否されます。

**有効化方法。** ホストの子ランタイム設定——Claude Code・Codex・Antigravity ホスト設定では `runtimes`、Pi・DSH ホスト設定では `antigravity` キー——に `antigravity` を追加します。

```json
"runtimes": {"antigravity": {"sandbox": true}}
```

任意のキー：`executable`（デフォルトは `PATH` 上の `agy`。`models` と `create` のモデルチェックも同じ `agy` に問い合わせます）、`model`（デフォルトのモデル ID）、`mode`（このホストの全子エージェントに適用する ACP セッションモード ID。agy 1.5.20 では `default`、`accept-edits`、`auto`、`plan` を提供）、`sandbox`（`agy acp --sandbox`）、および `add_dirs`（それぞれ `--add-dir` として渡される絶対パスディレクトリ群）。事前にユーザー自身で `agy` にログインしておいてください（graftling がそのログインを検査・管理することはありません）。

**モデル。** `"runtime": "antigravity"` を指定した `models` は、新しい `agy acp` を立ち上げてこのログインで利用可能なモデル一覧を問い合わせます（プロンプトは送らないためクォータは消費されませんが、`agy` 側に空の Session が記録される場合があります）。`create` は指定された `model` を厳密に実行するか失敗し、省略時は `agy` の現在のモデル（`status` の `resolved_model` に表示）を使用します。`reasoning_effort` は `agy` の思考レベル（`low`、`medium`、`high`、`xhigh`）を設定します。

**承認。** `agy` の権限リクエストは親の応答を待機します。`requests` が各リクエスト（メソッド `session/request_permission`、`agy` の選択肢をそのまま保持）を表示し、`reply` が `{"optionId": "allow"}`、`{"optionId": "deny"}`、または `{"outcome": "cancelled"}` で応答します。親は 1 回につき 1 件のリクエストを承認します（`allow_always` オプションは拒否されます）。`agy` は子自身の `subagents` 呼び出しを含むすべての MCP ツール呼び出しの前にも確認を求めます。`mode` が `"auto"` でレビュアーが設定されていない場合、子自身の管理対象 MCP サーバーとその宣言済みツール（`subagents` および同サーバー上の追加ホストツール。直接ツール名 `mcp_<server>_<tool>` と `call_mcp_tool` の双方に対応）のみを対象とし、`agy` のサンドボックス外実行（`BypassSandbox`）ではなく、かつ `agy` が許可オプションを提示しているリクエストに限り、graftling が親へ通知せずローカルで直接許可を返します（`allow_always` を優先し、なければ `allow_once`）。この挙動は単体テストおよびスタブテストで確認済みであり、実機の `agy acp` セッションではまだ観測されていません。他の MCP サーバー、未宣言ツール、他のセッションモード、許可オプションがない場合、および `BypassSandbox` リクエストは従来どおり親の承認を待機します。接続にレビュアーが設定されている場合は（`"auto"` モードを含め）常にまずレビュアーに問い合わせますが、レビュアーが承認できるのはその 1 件のリクエストのみであり、`agy` のサンドボックス外実行（`BypassSandbox`）は承認できず親に委ねられます。

**制限事項。**

- ターン実行中に送られた入力は、現在のターンが終了した後に次のターンを開始します（ACP には実行中のターンへ入力を差し込む仕組みがありません）。
- `mode` はそのホスト配下のすべての Antigravity 子エージェントに対するホスト側設定であり、`create` ごとに選択することはできません。
- 子エージェント内で `agy` がワークスペースの graftling Antigravity ホストプラグインを読み込んだ場合でも、プラグインは子のメンバーマーカーを検出してホストとしては動作しません。ただし、`agy acp` の子エージェントに他のワークスペース／ユーザーカスタマイズが読み込まれるか、および `--include-default-customizations` で何が変わるかは実機の `agy` では未確認です（graftling はそのフラグを渡しません）。
- アーカイブ内のイベント時刻は graftling 側の受信時刻です。また、`agy` の更新イベントにはモデル名が含まれないため、アーカイブされるモデル名は graftling が選択したモデルになります。

<a id="plugin-contract"></a>
## プラグイン仕様

graftling は Antigravity の公開ドキュメント（Plugins、Build plugins、Customization discovery、MCP、Lifecycle hooks、Settings）の規約に従ってこれらのエントリを構成しています。macOS 上の `agy` CLI では以下のとおり動作しました（2.0 アプリと IDE は未試行です）。

- ワークスペースプラグインは `<project>/.agents/plugins/<plugin>/` に配置され、プラグインルート直下に `plugin.json`、`mcp_config.json`、`hooks.json` を持ちます（CLI・2.0 アプリ・IDE 共通）。
- `plugin.json` の必須項目は `name`（kebab-case）のみです。`mcp_config.json` は `mcpServers.<key>` に `command`、`args`、`cwd`、`env`、およびツールごとの `tools.<name>.eager` を定義します。
- プラグインのサーバー名は `<plugin>_<server>` になります。eager ツールは `mcp_<server name>_<tool>` となり、lazy ツールは `call_mcp_tool`（`ServerName`、`ToolName`、`Arguments`）経由で呼び出されます。
- `hooks.json` はグループ名を各イベントへマッピングし、1 ファイルに複数グループを記述できます。`PreToolUse` と `PostToolUse` はツール名に対する正規表現マッチャー付きの `{matcher, hooks}` を取り、`SessionStart` と `Stop` はフラットなハンドラー配列を取ります。各ハンドラーは `{type: "command", command, timeout}` 形式で、プラグインルートを作業ディレクトリとしてシェル経由で実行されます。
- フック入力は標準入力（stdin）で渡されます。すべてのイベントに `artifactDirectoryPath`、`conversationId`、`cwd`、`hookEventName`、`lastUserInput`、`modelName`、`transcriptPath`、`workspacePaths` が含まれます。ツール系イベントには `stepIdx` と `toolCall`（`{args, id, name}`。`agy` は `args` に `toolSummary` を追加）が加わります。`PostToolUse` には `error`（ツールのエラー文字列、成功時は空）が加わります。`Stop` には `continuationActive`、`error`、`executionNum`、`fullyIdle`、`terminationReason` が加わり、セッション終了時だけでなく毎ターンの終了後に発火し（`terminationReason` は `NO_TOOL_CALL`）、サブエージェントの実行中は親の `Stop` が `fullyIdle: false` を報告します。
- フック出力は標準出力（stdout）へ返します。`PreToolUse` は `{decision, reason}` を返し、ドキュメント上 `allow` はユーザーポリシーに委ね、`deny` はブロックし、`ask` は確認を求め、`force_ask` はキャッシュ済み承認にかかわらず確認を求めます（フックは認証済みホストからこれら 4 値のみを転送し、`auto_approve` は決して返しません）。`{}` は `PostToolUse` の確認応答および `Stop` の停止許可を表し、ドキュメント上は非ゼロ終了時はフェイルオープン（通過）とされています。実機の `agy` CLI セッションで観測されたのは `allow` と `deny` のみであり、`ask` と `force_ask` の転送はスタブ・単体テストでの検証にとどまり、これらと後半 2 つのドキュメント記載挙動は実機セッションでは未観測です。
- フック環境内で観測された `ANTIGRAVITY_*` 変数は `ANTIGRAVITY_CONVERSATION_ID` のみであり、`ANTIGRAVITY_LS_ADDRESS`、`ANTIGRAVITY_CSRF_TOKEN`、`ANTIGRAVITY_AGENTAPI_EXE`、`ANTIGRAVITY_SOURCE_METADATA` はそこには現れませんでした。[通知プッシュ](#notices)用にホストが `agentapi` と関連変数を取得する MCP サーバー自身の起動環境や、graftling が `tool` フィールド付きの `ANTIGRAVITY_SOURCE_METADATA` を想定しているモデルツール呼び出し環境そのもののダンプ観測は行っていませんが、いずれにせよ子エージェントに `ANTIGRAVITY_*` 変数が渡ることは一切ありません（[拒否される設定・操作](#refusals)）。
- Antigravity のドキュメントによれば、Sidecar は `~/.gemini/config/sidecars/<id>/sidecar.json` に `command`・`args`・`restart_policy`・任意の `description` で宣言されてそのフォルダ内で動作し、`~/.gemini/config/config.json` の `sidecars.<id>.enabled` で有効化されます。またフックの `injectSteps` エントリは `{"systemMessage": {"systemMessage": <text>}}` を持ちます。
- 標準サンドボックス内の実機 `agy` セッションで確認できた事項：会話の `run_command` シェルは MCP サーバーを起動したプロセスの子孫であること、ワークスペースまたは `/tmp` 内ファイルの 2^32 を超えるバイト位置へのレコードロックが機能すること、実機の `ANTIGRAVITY_AGENTAPI_EXE`（モード 0755、本人所有、Antigravity アプリデータディレクトリ内）がホストの実行ファイル検査を通過すること、サンドボックスはワークスペースおよびシステムディレクトリ外へリンクする仮想環境の `bin/python` 実行を拒否する一方でワークスペース内の標準ライブラリスクリプトに対する `/usr/bin/python3` 実行は許可すること（また以前の検証で、ソケットは拒否されるがワークスペースや `/tmp` 内の 0600 FIFO は許可されることも確認済みです）。
- 実機実行ではまだ未確認の事項：Sidecar 自体が起動・登録を行うこと（および MCP サーバーを起動したプロセスの子孫になること）、フラットなハンドラー配列を持つ `PreInvocation` イベントの発火とモデルへの案内到達、ワークスペースおよび `/tmp` 外のデータルートにおける FIFO、呼び出し元の `ANTIGRAVITY_CONVERSATION_ID` と `ANTIGRAVITY_SOURCE_METADATA` を除いた状態での `send-message`。

<a id="troubleshooting"></a>
## トラブルシューティング

- `trustedWorkspaces` に言及する `authority-denied`：このセッションでプラグインフックが一度もホストへ届いていません。ワークスペースを信頼し、プラグインを有効化して、新しい会話を開始してください（`host.log` にも 1 度記録されます）。
- `PreToolUse` が "not running" で拒否される：ホストが起動していません。`antigravity-host.json` の横にある `host.log` で原因を確認してください。
- `PreToolUse` が担当外の会話として拒否される：ホストが処理するのは `agy` プロセス内のプロンプト付き最初の会話のみであるため、ネイティブサブエージェントや自身で開いた 2 つ目の会話は拒否されます。`agy` を終了し、プロジェクトフォルダ内で起動し直してください。
- `host-busy`：別のホスト（Antigravity または Claude Code ホスト）がプロジェクトのチャネルを使用中です。そちらを閉じるか、片方に専用の `root` と `channel_file` を設定してください。
- 通知が `wait` や次回結果でしか届かない：ホストが `agentapi` を持っていません。`host.log` に `subagents-notice agentapi registered` または `handshake refused` の行がないか確認し、`~/.gemini/config/config.json` で Sidecar が有効になっているか確認するか、会話のシェルから `register-agentapi --project <project>` を実行してください。

<a id="windows"></a>
## Windows

Windows 上で `antigravity` 子エージェントを実行した実績はまだありません。macOS 上の Windows エミュレーション下で、`.cmd` または `.bat` の `agy` ランチャーが graftling の固定引数付きで `cmd.exe` 経由で組み立てられることのみを確認しています。

ホスト本体も Windows では未試行です。生成されるフックコマンドは `cmd.exe` 向けにクォートされ、サーバーは Windows 版 Claude Code ホストと同様に（venv のベースインタープリタ経由で）起動するよう構成されています。Windows ではホストが他プロセスの環境変数を検査しないため、ツール呼び出し環境の拒否はフックコマンド自身の自己拒否のみとなります。また Windows には FIFO がないため、`configuration` は Sidecar を書き出さず、フックは何も依頼せず、`register-agentapi` は `unsupported-platform` で失敗します。
