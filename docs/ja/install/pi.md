# Pi ホスト

Pi 拡張機能を通じて、Pi の Session を子エージェントのホストとして実行します（概要は [README](../../../README.ja.md) を参照してください）。

<a id="prerequisites"></a>
## 前提条件

- Python 3.12 以上を提供する [uv](https://docs.astral.sh/uv/)。
- インストールされ、モデル選択およびログイン済みの Pi。graftling 側で最低バージョンの制限は設けていませんが、ソース整合と実機検証には Pi `1.4.0` を使用しました。
- Pi の子エージェントを使う場合は追加で[サンドボックス用ツール群](#what-a-pi-child-needs)が必要です（Pi ホスト配下の Claude・Codex・DSH 子エージェントには不要です）。
- Windows では [Windows の前提条件](../windows.md#prerequisites)に従ってください。Pi ホストは Windows でも動作しますが（実機ホストの Pi 1.4.0 で確認）、Pi の子エージェントは拒否されます。

<a id="install-graftling"></a>
## graftling のインストール

[README](../../../README.ja.md#install) の手順に従い、uv で graftling を 1 つインストールします（すべてのホストがこの単一のインストール環境を共有します）。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` は以降のコマンドで使う便宜上のシェル変数にすぎず、graftling 自身がこの変数を読むことはありません。拡張機能はインストール環境の Python を自力で検出するため、`GRAFTLING_PYTHON` の設定は任意です（後述の「使用する Python」を参照）。

<a id="distribution-pi-install"></a>
## 導入方式：`pi install`

インストール環境内の `graftling/pi/` ディレクトリは Pi パッケージになっています。Pi 自身のパッケージコマンドでインストールすると、Pi はその場所から拡張機能を読み込み、同じインストール環境の Python を実行するため、拡張機能と Python パッケージが常に同期されます（公開マーケットには登録されていません）。

```sh
PI_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.pi, pathlib; print(pathlib.Path(graftling.pi.__file__).parent)')"
pi install "$PI_PACKAGE"       # for you; add -l for this project only
```

`pi install -l` はプロジェクトの `.pi/settings.json` にのみ書き込みます。プロジェクトが信頼（trust）されると Pi がその宣言を読み込みます（1 回限りの実行で信頼するには `--approve` を渡します）。

> サンドボックス内での確認済み範囲（分離された `PI_CODING_AGENT_DIR`・モデル未ログイン状態の Pi 1.4.0）：wheel インストール環境のこのディレクトリに対して `pi install -l` を実行して Session を起動すると、`<project>/.agents-control/live/pi-host` が立ち上がることを確認しました。未確認：`pi install` 後に実際に `subagents` ツールを使うモデルターン、および `-l` なしの `pi install`。

<a id="local-files--e-for-one-invocation"></a>
## ローカルファイル：1 回限りの `-e` 実行

何もインストールせず、単発実行として拡張機能を読み込むには以下を実行します。

```sh
pi -e "$PI_PACKAGE/extension.mjs"
```

<a id="data-root-and-configuration"></a>
## データルートと設定

フラグも `GRAFTLING_DATA_ROOT` も指定しない場合、データルートのデフォルトは `<project>/.agents-control` となり、存在しなければ自動作成されます。`<project>` は Session の作業ディレクトリ（`ctx.cwd`）であり、Pi 1.4.0 では常に `pi` を起動したディレクトリになります（Pi に変更オプションはありません）。Claude Code・Codex・DSH ホストも同じデフォルトを共有するため、プロジェクト内の全ホストが 1 つのデータルートを共有しつつ、各 Main Session からは自身の子エージェントのみが見えます。

`GRAFTLING_DATA_ROOT` に絶対パスディレクトリを設定すると、`<project>/.agents-control` の代わりにそのパスが使われます。これは全ホスト共通の環境変数であり、データルートを変更する際の推奨手段です。

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

ディレクトリが存在しなければ作成され、相対パスや作成できないパスは変数名を示したメッセージで起動を停止します。`GRAFTLING_DATA_ROOT` が指定するのはディレクトリ場所のみであるため、ランタイム別の子エージェント設定を行うには引き続き `--agents-config` が必要です（両方指定された場合は `--agents-config` が優先されます）。

**Pi の子エージェントには追加の要件があります。** デフォルトのデータルートは読み取り可能なプロジェクトディレクトリの内部にあるため、Pi の子エージェントは拒否されます（`Pi cannot deny reading <project>/.agents-control inside the readable <project>`）。Claude・Codex・DSH の子エージェントがこの理由で拒否されることはありません（この条件の実機ホスト確認は DSH 子エージェントで実施済みです）。Pi の子エージェントを使うには、以下を行ってください。

- `GRAFTLING_DATA_ROOT` または `--agents-config` を使って、プロジェクト外にデータルートを設定する。
- [Pi 子エージェントに必要なツール](#what-a-pi-child-needs)（agent-sandbox、srt、node、rg）をインストールする。

どちらの設定も与えられておらず、かつ Session の作業ディレクトリが既存の絶対パスディレクトリでない場合、Session には `subagents` ツールが付与されません。データルートを作成できない場合も同様に、`GRAFTLING_DATA_ROOT` と `--agents-config` を案内するメッセージを出して起動を停止します。

DSH 管理下のコンテキスト内（`DSH_SESSION_ID` または `DSH_AGENT_SOURCE` が設定されている状態）では、`GRAFTLING_DATA_ROOT` の有無にかかわらず、`--agents-config` がない限り拡張機能は何も動作しません。また、`subagents` ホストが起動した Pi 子エージェントの内部（`GRAFTLING_CONNECTION` が設定されている状態）では、継承された `GRAFTLING_DATA_ROOT` を無視し、独自ホストを立てずに所有者の接続を使用します。

**サブエージェントの子は何も起動しません。** Pi 自身のサブエージェントは Main ではありません。`PI_SUBAGENT_CHILD=1`（`pi-subagents` が設定）、`PI_SUBAGENT_DEPTH` が 0 より大きい（`pi-subagent` が設定）、または Session に永続 Session ファイルがない場合（Pi 同梱のサブエージェント例が使う `pi --no-session`）は、`--agents-config` や `GRAFTLING_DATA_ROOT` の有無にかかわらず、拡張機能はホストを起動せず、データルートも作らず、エラーも出しません。`subagents` ツールを持つのは、サブエージェントを起動した元の Main Session のみです。

これにはユーザー自身が `pi --no-session` で起動した場合も含まれ、その Session には `subagents` ツールが付与されません。graftling を使うには、Session ファイルあり（デフォルト）で `pi` を起動してください。

明示的な設定ファイルを使う場合は、`--agents-config <file>` を渡します。

<a id="minimal-explicit-configuration"></a>
### 最小の明示的設定

`/absolute/pi-host.json` の例：

```json
{"root": "/absolute/agents-data"}
```

指定可能なキーは `root`（必須、絶対パス）、`pi`、`claude`、`codex`、`dsh` です。それ以外のキーがあると起動が停止します。

接続やプリセット用の `config.yml` は `root` 内に配置します。[設定](../configuration.md)を参照してください。

<a id="start-it"></a>
## 起動方法

```sh
pi                                          # data root <project>/.agents-control
GRAFTLING_DATA_ROOT=/absolute/agents-data pi   # another directory
pi --agents-config /absolute/pi-host.json   # an explicit configuration
```

`pi install` を実行していない場合は、`-e "$PI_PACKAGE/extension.mjs"` を追加してください。

**使用する Python。** `GRAFTLING_PYTHON` が設定されていれば、`graftling` を持つ Python インタープリタとしてそれが使われます。未設定の場合、拡張機能は自身が読み込まれたインストール環境の Python を探します。

- まず、拡張機能を保持している `site-packages` に隣接するインタープリタ（`<prefix>/lib/pythonX.Y/site-packages/graftling/pi/` から `<prefix>/bin/pythonX.Y`、`python3`、`python` へ対応付け）。
- 次に、ソースチェックアウトからの editable インストールをカバーするため、`PATH` 上の `python3` および `python`。

候補のインタープリタが採用されるのは、`python -I`（ネットワーク通信不要）でその同じディレクトリから `graftling` を import できた場合のみです。一致するものがなければ、`GRAFTLING_PYTHON` を案内するメッセージを出して起動が停止します。

起動拒否は Pi の `Extension error (<path>/extension.mjs): <message>` として表示され、ホスト側での拒否の場合はさらに `{"error": {"code", "message"}}` が 1 行追加されます。Pi 1.4.0 では、この場合でも Session 自体は開き、`subagents` ツールなしでプロンプトを実行します。

**無効化する方法。** Pi パッケージ自体がオン／オフのスイッチになります。

- プロジェクト単位のインストールなら `pi remove -l "$PI_PACKAGE"`（未信頼プロジェクトでは `--approve` が必要）、個人インストールなら `pi remove "$PI_PACKAGE"`。
- 単発実行だけ無効化するなら `pi --no-extensions`。
- `pi config` でも拡張機能を無効化できます（実機未確認）。

デフォルトホストを無効化する環境変数はありません。サンドボックス内での検証では、`pi remove -l --approve` 後や `--no-extensions` 付きで Pi を起動した場合、`.agents-control` ディレクトリは作成されませんでした。

> サンドボックス内の wheel インストール環境で確認済み（Pi 1.4.0、分離された `PI_CODING_AGENT_DIR`、モデル未ログイン、フラグ・環境変数なし）：
>
> - 自動検出した Python を使って起動時に `<project>/.agents-control/live/pi-host` が立ち上がったこと。
> - インタープリタを持たない場所へコピーしたパッケージでは `GRAFTLING_PYTHON` エラーになったこと。
> - `GRAFTLING_PYTHON` と `--agents-config` を併用すると、指定した明示的 `root` で動作したこと。
>
> 未確認：この構成で実際に子エージェントを作成するモデルターン。

<a id="see-that-it-worked"></a>
## 動作確認

- モデルは MCP サーバー `graftling` を通じて `mcp__graftling__subagents` として公開される `subagents` ツールを呼び出せます。
- モデルに `subagents` ツールを使って 1 単語だけ答える Claude 子エージェントを作成するよう指示すると、Pi Session 内に `[subagents notice from <agent> · completed · execution <execution>]` というタイトルのメッセージが表示されます。
- その後 `status` を確認すると、`last_result.notification: delivered` となり、`last_message` にも子の回答が残っています。

プリントモードでも動作しますが、UI のない Session ではターンが開始された後にのみ保留中の通知が配信されます。

<a id="children-on-other-runtimes"></a>
## 他ランタイム上の子エージェント

`create` の `runtime` でドライバーを選択します。`claude` は追加設定不要ですが、`pi` の子エージェントにはサンドボックス設定が、`dsh` にはモデル指定が必要です。各ランタイムのデフォルト設定は以下のように記述します。

```json
{
  "root": "/absolute/agents-data",
  "claude": {"model": "claude-sonnet-5-5"},
  "dsh": {"model": "deepseek-flash", "api_key_env": "DEEPSEEK_API_KEY"},
  "codex": {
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
  },
  "pi": {
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `claude`：[Claude ホストの `settings`](claude-code.md#minimal-configuration)と同じキーを受け付けます。子エージェントのデフォルトは読み取りアクセスであり、Claude Code 2.1.299 以降が必要です。
- `dsh`：`model` が必須です。子エージェントのデフォルトは `read-only` サンドボックスであり、DSH 0.2.0-rc.2 以降が必要です。
- `codex`：[`graftling.codex.host --settings`](codex.md) が読み取る JSON 形式を指定します。これがない場合、Codex の `create` は `invalid-config` で失敗します。
- `pi`：子エージェントのデフォルトを上書きします（省略時は親のプロバイダー・モデル・Pi を引き継ぎます）。あわせて `sandbox_python`（`agent_sandbox` を持つ Python）と `sandbox_path`（`srt`、`node`、`rg` に到達できるパス。[Pi 子エージェントに必要なツール](#what-a-pi-child-needs)を参照）を指定します。子エージェントのデフォルトは `worktree_access: read` です。データルートは Pi 子エージェントが作業するディレクトリの外側に置く必要があるため、`root` は Pi を起動するディレクトリの外に設定してください。

1 つの子エージェントだけモデルを上書きするには、`create` 時に `model` を指定します。

> 実機ホストでは未確認：このホスト配下での Codex・DSH・Pi 子エージェント（Claude 子エージェントは実機ホストで実行済みです）。

<a id="what-a-pi-child-needs"></a>
## Pi 子エージェントに必要なツール

どのホスト上であっても、Pi の子エージェントは常にネイティブサンドボックス内で動作するため、Pi 本体に加えて以下の 4 つのツールをホスト側で用意する必要があります（graftling をインストールしただけでは入りません）。

| 必要なもの | 入手元 |
| --- | --- |
| `agent_sandbox` を import できる Python（`sandbox_python` に設定） | `https://github.com/anonx3247/agent-sandbox.git` のコミット `705d8801356e758819dfbbe4fba7022fe96475f8`（`agent-sandbox` 0.1.0） |
| 子の `PATH` 上の `srt`（`sandbox_path` に設定） | npm パッケージ `@anthropic-ai/sandbox-runtime` 0.0.49 |
| 子の `PATH` 上の `node` | Node.js |
| 子の `PATH` 上の `rg` | ripgrep（これがないと `srt` が起動を拒否します） |

```sh
PI_SANDBOX=/absolute/pi-sandbox
python3 -m venv "$PI_SANDBOX/venv"
"$PI_SANDBOX/venv/bin/python" -m pip install \
  "git+https://github.com/anonx3247/agent-sandbox.git@705d8801356e758819dfbbe4fba7022fe96475f8"
npm --prefix "$PI_SANDBOX/srt" install --ignore-scripts --save-exact \
  @anthropic-ai/sandbox-runtime@0.0.49
```

そのうえで、`sandbox_python` に `$PI_SANDBOX/venv/bin/python` を指し、`sandbox_path` に `$PI_SANDBOX/srt/node_modules/.bin`、`node` と `rg` のあるディレクトリ、および `/usr/bin:/bin:/usr/sbin:/sbin` を設定します（パスはすべて絶対パスにする必要があります）。これらをお使いのホストの Pi セクションに設定してください：[Claude Code](claude-code.md#children-on-other-runtimes)、[Codex](codex.md#children-on-other-runtimes)、[DSH](dsh.md#children-on-other-runtimes)、およびこのホストの [`pi` セクション](#children-on-other-runtimes)。

依存ツールが不足している場合の挙動は、ホストによって異なります。

- **Claude Code および Codex ホスト**は起動時に `runtimes.pi` エントリを検証します。`sandbox_python` が実行できないか `agent_sandbox` を import できない場合、あるいは子の `PATH` に `srt` または `node` がない場合、修正すべき設定項目を示して `runtime-unavailable` で起動を停止します。
- **Pi および DSH ホスト**は起動時にはこれらを検証しません。ホスト自体は通常どおり起動し、Pi 子エージェントの起動時点で失敗します（`create` がエラーメッセージに原因を添えて `last_result.outcome: failed` を返します）。

なお `rg` については Claude Code と Codex の起動時チェックからも除外されているため、`rg` がない場合はどのホストでも子エージェントの起動時点で失敗します。

また、子エージェントにデータルートの読み取りを禁止する必要があるため、graftling のデータルートも Pi 子エージェントが作業するディレクトリの外側に配置してください（お使いのホストのガイドを参照）。

Windows では Pi の子エージェントは拒否されます（[Windows](../windows.md#pi-is-a-host-only)）。

> 実機ホストでは未確認：上記のインストールコマンド文字列そのままの実行（実機実行では同じ 2 つの固定ソースを用いた同等のインストール環境を使用しました）。

<a id="upgrade"></a>
## アップグレード

1. [README](../../../README.ja.md#install) に従って uv 環境をアップグレードします（タグなしインストールの場合は `uv tool upgrade graftling`）。インストール先ディレクトリはそのまま維持されます。
2. `pi install` を使っていた場合は、Pi が新しい拡張機能を読み込むよう同じ `$PI_PACKAGE` に対して再実行します（ディレクトリが変わるのは uv が異なる Python マイナーバージョンを選んだ場合のみです）。`-e` を使っている場合は追加作業は不要です。
3. 同じ設定で Pi を起動します。同じ Session を再開すると新しいホストがバインドされ、保持されていた通知が配信されます。

> 実機ホストでは未確認：以前インストールしたこのパッケージに対する `pi install` の上書き再実行。

<a id="limits"></a>
## 制限事項

- ターン途中の Pi 親へ送られた通知は、そのターンの終了まで待機します。そのため、親がすでに権限リクエストへ応答した後にそのリクエスト通知が届き、1 モデルターン余分に消費することがあります（実機実行中に 1 度観測されました）。
- `session_shutdown`（終了、reload、新規作成、再開、または fork）の際、ホストは合計 10 秒以内にすべての子エージェントを停止させます。停止を確認できなかったエージェントは stderr の `stop-unconfirmed` 行に列挙され、ホストは非ゼロで終了し、拡張機能のシャットダウンハンドラーがそのテキストで reject します。
- 保持された通知はその Session に紐づくため、新規作成または fork された Session には引き継がれません。
- このホストでは `subagents` 呼び出しは逐次実行されます。
- Pi の接続は `base_url` に対応していません。エンドポイントを変える場合は、その接続のホームディレクトリ内にある Pi 自身の `models.json` にプロバイダーとして宣言してください。
- 接続のホームディレクトリ内にある拡張機能はレビュー後に呼び出しの入力を書き換えることができ、また同所に `graftling` という名前の `mcp.json` サーバーがあるとレビュー対象外の名前を共有してしまいます。そのホームディレクトリの安全性はユーザー自身の信頼判断に委ねられます。
