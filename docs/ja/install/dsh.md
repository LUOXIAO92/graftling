# DSH ホスト

DSH プラグインを使って、DeepSeek Harness (DSH) のメイン Session を子エージェントのホストとして実行します（概要は [README](../../../README.ja.md) を参照してください）。

<a id="prerequisites"></a>
## 前提条件

- Python 3.12 以上を提供する [uv](https://docs.astral.sh/uv/)。
- ログイン済みまたは API キー設定済みの DSH 0.2.0-rc.2 以降。それより古いバージョンやバージョンを読み取れないビルドは拒否されます（ソース整合と実機検証には DSH `0.2.2-alpha.2` を使用しました）。
- `dsh plugin add` を使う場合は `pnpm`（プロファイルディレクトリ内で `pnpm` を実行します。`--patch` の場合は不要です）。
- Windows では、npm のインストールスクリプト省略が `pnpm` に与える影響を含め、[Windows の前提条件](../windows.md#prerequisites)に従ってください（Windows 実機では DSH 0.2.2-rc.5 がホストと子エージェントの双方で動作しました）。

<a id="install-graftling"></a>
## graftling のインストール

[README](../../../README.ja.md#install) の手順に従い、uv で graftling を 1 つインストールします（すべてのホストがこの単一のインストール環境を共有します）。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` は以降のコマンドで使う便宜上のシェル変数にすぎず、graftling 自身がこの変数を読むことはありません。プラグインはインストール環境の Python を自力で検出するため、`GRAFTLING_PYTHON` の設定は任意です（[プラグインが実行する Python](#which-python-the-plugin-runs)）。

<a id="distribution-dsh-plugin-add"></a>
## 導入方式：`dsh plugin add`

インストール環境内の `graftling/dsh/` ディレクトリは、`graftling-dsh` という名前の DSH プラグインバンドルになっています。DSH のプラグインコマンドでプロファイルごとに 1 度追加します（公開マーケットには登録されていません）。

```sh
DSH_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print(pathlib.Path(graftling.dsh.__file__).parent)')"
dsh plugin --profile headless add "$DSH_PACKAGE"
```

`headless`、`web`、`tui`、`acp`、`sdk` のすべてのプロファイルで同じように動作します。DSH は `pnpm` を実行し、ファイルをコピーせずにプロファイルの `node_modules/graftling-dsh` を `$DSH_PACKAGE` へリンクします（`"graftling-dsh": "link:<that directory>"` として保存されます）。

他に必要な作業はありません。次回の Session から `subagents` ツールが利用可能になり、プロジェクトの `.agents-control` ディレクトリにデータが保存されます（[データルートと設定](#data-root-and-configuration)）。

> 実機ホストで確認済み：DSH 0.2.2-rc.5 および pnpm 12.21.0 を用い、インストール済みの `graftling/dsh` ディレクトリに対する `dsh plugin add` が `graftling-dsh` を `link:` 依存関係として登録することを確認しました。未確認：uv インストール環境から追加したプロファイルでの Session 実行。

<a id="which-python-the-plugin-runs"></a>
### プラグインが実行する Python

プラグインは、自身のインストール環境に含まれる Python を使ってホストと `subagents` MCP サーバーの両方を起動します。ビルドやダウンロードは行われず、DSH ホーム配下へ何かが書き込まれることもありません。

| ケース | 動作 |
| --- | --- |
| `GRAFTLING_PYTHON` が設定されている | 検証を行わず、指定されたパスをそのまま使用します |
| 未設定・インストール環境から追加されたプラグイン | そのインストール環境の Python を使用します。プラグインの実パス `<installation>/lib/pythonX.Y/site-packages/graftling/dsh/` から、`<installation>/bin/pythonX.Y`、なければ同所の `python3`、さらに `python` の順で実行します |
| 未設定・開発チェックアウト | `PATH` 上の `python3`（なければ `python`）がこのチェックアウト自体を import できる場合（editable インストール）にそれを実行します |
| いずれもプラグイン自身の graftling を import できない | `graftling-dsh: no Python that imports this graftling (...) was found; tried ...` に続けて README の `uv tool install` コマンド（プラグインのバージョンタグ付き）と代替手段の `GRAFTLING_PYTHON` を示し、起動を拒否します（[起動が拒否される場合](#a-refused-start)） |

Python が有効とみなされるのは、プラグイン自身のディレクトリから `graftling` を import できる場合に限られます。これによりプラグインと Python パッケージが常に同一インストール環境に保たれ、インストール環境から切り離してコピーされたプラグインディレクトリ（Git URL から直接入れた場合など）は拒否されます。

Windows では、インストール環境のパスは `<installation>\Lib\site-packages\graftling\dsh\` および `<installation>\Scripts\python.exe`（なければ同所の `python.exe`）になります。venv の `python.exe` は自身の子プロセスとしてインタープリタを起動するランチャーであるため、プラグインは `__PYVENV_LAUNCHER__` に venv の Python を指した状態でベースインタープリタを直接起動し、ホストの要件どおりホストと MCP サーバーを DSH の `node` プロセスの直接の子プロセスに保ちます（実機ホストで確認済み）。

<a id="local-files---patch-for-one-invocation"></a>
## ローカルファイル：1 回限りの `--patch` 実行

何もインストールせず、プラグインを指定したパッチファイルを書いて単発実行に渡すこともできます。

```sh
cat > /absolute/agents-host.patch.yml <<EOF
- insert:
    - id: agents-host
      name: $DSH_PACKAGE/plugin.mjs
EOF
```

作成したファイルを後述の `dsh` コマンドに `--patch /absolute/agents-host.patch.yml` として渡します。

Windows では、`name` にはファイルパスではなくプラグインの `file:` URL を指定する必要があります。DSH のプラグインローダーは `name` を ES モジュール指定子として import するため、`C:\...` のようなドライブパスは Node に URL スキームと解釈されてエラー（`ERR_UNSUPPORTED_ESM_URL_SCHEME`）になり、ローダーはエラーをログに出すだけでその行を読み込みません。URL を出力するには以下を実行します。

```sh
"$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print((pathlib.Path(graftling.dsh.__file__).parent / "plugin.mjs").as_uri())'
```

graftling 自身も Windows 上で DSH 子エージェント用のパッチ行を書く際はこの形式を使用しています（手書きの `--patch` ファイルを Windows 実機ホストで走らせる検証は未実施であり、Windows 実機検証では `dsh plugin add` を使用しました）。

<a id="data-root-and-configuration"></a>
## データルートと設定

<a id="default-the-projects-agents-control"></a>
### デフォルト：プロジェクトの `.agents-control`

`GRAFTLING_DSH_CONFIG` と `GRAFTLING_DATA_ROOT` の両方が未設定または空の場合、各メイン Session のホストは他のホストと同じデフォルトである `<project>/.agents-control` にデータを保存します。ディレクトリが存在しなければ自動作成されます（作成されるのは `.agents-control` のみであり、プロジェクトディレクトリ自体は既存の必要があります）。この場合、ホストはランタイム別の追加設定を持たず、`{"root": "<project>/.agents-control"}` を設定したのと同等になります。

`<project>` は Session 作成時に DSH が記録する作業ディレクトリです。

- `headless` および TUI：`dsh` を起動したディレクトリ。
- Web インターフェース：Session が属する Workspace フォルダ（どの Workspace にも属さない Session では `dsh web` を起動したディレクトリ）。

> 推測（DSH 0.2.2-rc.5 のソース読解に基づく）：上記の作業ディレクトリ決定ルール。TUI と Web インターフェースはいずれもこのプラグインを付けて実機実行していません。

作業ディレクトリが記録されていない Session や、既存の絶対パスディレクトリではないパスが記録された Session にはホストが作られず、Session の起動自体が失敗します（[起動が拒否される場合](#a-refused-start)）。エラーには `graftling-dsh: this DSH Session records no usable project directory (...)` と出力され、解決策として `GRAFTLING_DATA_ROOT` と `GRAFTLING_DSH_CONFIG` が案内されます。`.agents-control` を作成できないプロジェクトディレクトリも同様に `Cannot create the default data root ...` で拒否されます。ホームディレクトリに対する特別扱いはなく、`~` で起動した Session は（`~` で起動した Claude Code と同様に）`~/.agents-control` にデータを保持します。

<a id="another-directory-graftling_data_root"></a>
### 別のディレクトリを指定する：`GRAFTLING_DATA_ROOT`

`GRAFTLING_DATA_ROOT` に絶対パスディレクトリを設定すると、その DSH プロセスの全 Session で `<project>/.agents-control` の代わりにそのパスが使われます。これは全ホスト（Claude Code、Codex、Pi、DSH）共通の単一の環境変数であり、データルートを変更する際の推奨手段です。

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

ディレクトリが存在しなければ作成され、相対パスや作成不可能なパスを指定すると変数名を示したメッセージで起動が停止します。`GRAFTLING_DATA_ROOT` が指定するのはディレクトリ場所のみであるため、ランタイム別の設定を行うには引き続き [`GRAFTLING_DSH_CONFIG`](#explicit-configuration-graftling_dsh_config) が必要です（両方設定された場合は `GRAFTLING_DSH_CONFIG` が優先されます）。他の環境変数と同様に子エージェントにも継承されますが、DSH の子エージェントは `GRAFTLING_CONNECTION` を保持するため、子側のプラグインは非アクティブのまま保たれます（[無効化する方法](#turning-it-off)）。

<a id="sharing-agents-control-with-claude-code"></a>
### Claude Code との `.agents-control` 共有

DSH ホストと [Claude Code ホスト](claude-code.md)は、共通の `.agents-control` ディレクトリを使って同じプロジェクトを同時に担当できます。

- 各メイン Session から見えるのは自身が作成した子エージェントのみ（`status`、`wait`、通知）であり、他方のホストに属する子エージェントは見つかりません。
- 複数の DSH Session が 1 つの設定ルートを共有するときと同様、レコードはエージェント単位でロックされアトミックに更新されます。
- DSH ホストのエンドポイントは `live/dsh-host/` 配下に置かれ、Claude Code 用の `claude-host.json`、`host.log`、`live/channel.json` に書き込むことはありません。Claude Code 側の「1 プロジェクト 1 ホスト」チェックも DSH ホストを無視します。
- 両ホストとも同じ `config.yml` を読み取ります。片方のホストにドライバーがない接続や、このマシンで実行できない接続が含まれていると、そのホストの起動が停止します（接続名を示して `unsupported-runtime` または `runtime-unavailable`）。設定を追加しない限り Claude Code ホストは Claude 子エージェントのみをサポートする一方、DSH ホストはデフォルトで DSH・Claude・Codex ドライバーを有効化し、Pi は `pi` セクションがあるときのみ有効化します。共有の `config.yml` には両方のホストが実行できる接続のみを宣言するか、片方のホストに専用の `root` を与えてください。
- アーカイブ（`save_normalized_sessions`）は Session ID ごとに保存されるため衝突しません。

`claude-host.json` で別の `root` を設定している Claude Code プロジェクトはそこにデータを保持しますが、DSH ホストはそのファイルを読み取りません。共有したい場合は、DSH 側で `GRAFTLING_DATA_ROOT` にその `root` を設定するか、同じ `root` を持つ設定ファイルを `GRAFTLING_DSH_CONFIG` で指定してください（両ホストに同じ `GRAFTLING_DATA_ROOT` を設定すれば、どちらの JSON ファイルも使わずに 1 つのディレクトリを共有できます）。

<a id="explicit-configuration-graftling_dsh_config"></a>
### 明示的な設定ファイル：`GRAFTLING_DSH_CONFIG`

`GRAFTLING_DSH_CONFIG` でファイルを指定すると、作業ディレクトリや `GRAFTLING_DATA_ROOT` にかかわらず、その DSH の全 Session がその設定ファイルに従います。ランタイム別の設定（[後述](#children-on-other-runtimes)）が必要な場合に使用します。以下は `/absolute/dsh-host.json` の最小例です。

```json
{"root": "/absolute/agents-data"}
```

指定可能なキーは `root`（必須、絶対パス）、`dsh`、`claude`、`codex`、`pi` です。それ以外のキーがあると起動が停止します。ランタイム別設定（[後述](#children-on-other-runtimes)）にはこのファイルが必須です。

接続やプリセット用の `config.yml` はデータルートに配置します。[設定](../configuration.md)を参照してください。

<a id="turning-it-off"></a>
### 無効化する方法

`dsh plugin --profile <profile> remove graftling-dsh` で該当プロファイルからプラグインを削除します（他のプロファイルには残ります）。また、それ自身がエージェントとして動いている DSH 内部（`GRAFTLING_CONNECTION` または `DSH_AGENT_PACKAGE` が設定されている状態）では、`GRAFTLING_DATA_ROOT` や `GRAFTLING_DSH_CONFIG` の有無にかかわらずプラグインは自動的に非アクティブになります（Web 版 Plugins 画面のトグル操作は未確認です）。

<a id="start-it"></a>
## 起動方法

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless "Your task."
```

`GRAFTLING_PYTHON` の設定は不要です（[プラグインが実行する Python](#which-python-the-plugin-runs)）。[別のディレクトリ](#another-directory-graftling_data_root)を使う場合は `GRAFTLING_DATA_ROOT=/absolute/agents-data` を、[明示的な設定ファイル](#explicit-configuration-graftling_dsh_config)を使う場合は `GRAFTLING_DSH_CONFIG=/absolute/dsh-host.json` を付与します。プロファイルにエンドポイント指定がない場合 DSH は `DEEPSEEK_BASE_URL` を読み取るため、`env -u` はこのメイン Session 自身のエンドポイントにのみ影響します（DSH の子エージェントはその変数を無視します）。

同じディレクトリから `headless` Session を継続するには、以下を実行します。

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless --session-id "<session id>" "Next task."
```

<a id="a-refused-start"></a>
### 起動が拒否される場合

ホストの起動が拒否されると、DSH Session 自体の起動も失敗します。ホストが `{"error": {"code", "message"}}` を 1 行出力するか、起動前にプラグインが拒否し、DSH の `agent/created` ハンドラーがそのテキストで失敗します。プラグインはデフォルトで有効なため、Python インタープリタが見つからない場合、有効な作業ディレクトリがない Session、`.agents-control` を作成できないパスなどがこれに該当します。`headless` での実機観測では、`dsh: graftling-dsh: ...` とメッセージだけを表示して終了コード `1` で終了し、タスクは実行されませんでした。メッセージに示された原因を解消するか、[無効化する方法](#turning-it-off)に従ってプロファイルからプラグインを外してから再起動してください（TUI および Web インターフェースでの起動拒否は未確認です）。

> uv 単体インストールからの実機通し検証は未実施：上記手順はクリーン環境でそのまま動くよう記述されており、以前の検証では `--patch` を付けた実機の DSH 0.2.2-alpha.2 に対して同じホストを実行しています。

<a id="see-that-it-worked"></a>
## 動作確認

- モデルは MCP サーバー `graftling` を通じて `mcp__graftling__subagents` として公開される `subagents` ツールを呼び出せます。
- モデルに対し、（DSH 自身のサブエージェントではなく）`subagents` ツールを使って 1 単語だけ答える Claude 子エージェントを作成し、タスクを終える前に `wait` するよう指示します。
- Session 内には、Markdown 描画された回答の上に `<agent> · completed` として通知が表示され、その下の DSH ネイティブカードにモデル向けテキスト `[Graftling notice from <agent> · completed · execution <execution>]`、回答、および `Facts:` 行が格納されます。
- `status` には `last_result.notification: delivered` および `state: standby` が表示されます。

<a id="children-on-other-runtimes"></a>
## 他ランタイム上の子エージェント

`create` の `runtime` でドライバーを選択します。`dsh` と `claude` は追加設定なしで動作します。DSH の子エージェントは、接続で別の DSH 対応プロバイダー（`opencode-go` や `openrouter` など。その接続の `api_key_env` が必須）を指定しない限り `deepseek-official` プロバイダー上で動作し、接続で `home` を宣言しない限り分離生成された DSH ホーム内で環境変数のキーを使って実行されます——詳細と未確認範囲については [DSH 子エージェントのプロバイダー・ホーム・キー](../configuration.md#a-dsh-childs-provider-home-and-key)を参照してください。各ランタイムのデフォルト設定は以下のように記述します。

```json
{
  "root": "/absolute/agents-data",
  "dsh": {"sandbox": "workspace-write", "api_key_env": "DEEPSEEK_API_KEY"},
  "claude": {"model": "claude-sonnet-5-5"},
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
    "executable": "/absolute/path/to/pi",
    "provider": "deepseek",
    "model": "deepseek-flash",
    "agent_dir": "/absolute/home/.pi/agent",
    "instructions": "",
    "worktree_access": "read",
    "api_key_env": "DEEPSEEK_API_KEY",
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `dsh`：`sandbox` のデフォルトは `read-only`、`model` のデフォルトは親の現在のモデルです。
- `claude`：[Claude ホストの `settings`](claude-code.md#minimal-configuration)と同じキーを受け付けます。子エージェントのデフォルトは読み取りアクセスであり、Claude Code 2.1.299 以降が必要です。
- `codex`：[`graftling.codex.host --settings`](codex.md) が読み取る JSON 形式を指定します。これがない場合、Codex の `create` は `invalid-config` で失敗します。
- `pi`：完全な Pi 子リクエストを指定します。`api_key_env` 以外の全フィールドが必須であり、`worktree_path` にはホストの作業ディレクトリが設定されます。これがない場合、Pi の `create` は `unsupported-runtime` で失敗します。[Pi 子エージェントに必要なツール](pi.md#what-a-pi-child-needs)が必要であり、データルートは Pi 子エージェントが作業するディレクトリの外側に置く必要があります。

1 つの子エージェントだけモデルを上書きするには、`create` 時に `model` を指定します。

> 実機ホストでは未確認：このホスト配下での Codex・DSH・Pi 子エージェント（Claude 子エージェントは実機ホストで実行済みです）。

<a id="upgrade"></a>
## アップグレード

1. [README](../../../README.ja.md#install) に従って uv 環境をアップグレードします（タグなしインストールの場合は `uv tool upgrade graftling`）。インストール先ディレクトリは変わらないため、プロファイルのリンクもそのまま維持されます。
2. DSH が新しいバンドルのバージョンとパッチを読み取るよう、各プロファイルで `dsh plugin add "$DSH_PACKAGE"` を再実行します（uv が異なる Python マイナーバージョンを選んで `$DSH_PACKAGE` の場所が変わった場合には必須です）。`--patch` を使っている場合は更新後の `$DSH_PACKAGE` を使用してください。
3. 同じ設定で DSH を起動します。Session を開き直すと新しいホストがバインドされ、保持されていた各通知が 1 度ずつ配信されます。

> 実機ホストでは未確認：以前インストールしたこのパッケージに対する `dsh plugin add` の上書き再実行。

<a id="limits"></a>
## 制限事項

- 実行中の親への通知は、現在のモデル応答またはツール呼び出しが終わった次のステップで届きます。
- `headless` の DSH は、自身のタスクがアイドルになると graftling の子エージェントを待たずに終了し、稼働中の子エージェントをすべて停止させます。タスク内で子エージェントの回答が必要な親は、終了前に必ず `wait` を呼び出してください（後から発生した通知は Session 再開時に届きます）。
- DSH または Session が停止している間、通知は配信されずに保持されます。再開時、親がすでに `status` や `wait` で読み取っていない通知がそれぞれ 1 度だけ届きます。
- `headless` ランナーの最終 Session 書き込みからプロセス終了までの隙間に受理された通知は、`delivered` と記録されつつも Session ファイルに書き込まれない場合があります（上流の DSH 側の挙動によるものです）。
- ホストが停止を確認できなかったエージェントは stderr の `stop-unconfirmed` 行に列挙され、ホストは非ゼロで終了し、プラグインがそのテキストを DSH ロガーに出力します。Session 画面には表示されないため、次のホスト上で `status` から子の状態を確認してください。
- このホストでは `subagents` 呼び出しは逐次実行されます。
- DSH ドライバーが実行するのは、`deepseek-official`、または接続でプロバイダー名と `api_key_env` を明示した場合はインストール済み DSH が pi-ai カタログで提供するプロバイダーです（`api_key_env` のないプロバイダーや DSH 非対応のプロバイダーは拒否されます）。後者の子エージェントは `DEEPSEEK_API_KEY` を持たないため、接続の `pass_env` で追加しない限り DSH の Web 検索は失敗します（Web 取得はそのまま動作します。[設定](../configuration.md#a-dsh-childs-provider-home-and-key)を参照）。
- `DEEPSEEK_BASE_URL` や `DEEPSEEK_SEARCH_BASE_URL` で DSH 子エージェントの接続先を変えることはできません。代わりに接続または DSH 設定の `base_url` で宣言してください。なお、別オリジン向けの接続キーとして `DEEPSEEK_API_KEY` を使うと、Web 検索も同じエンドポイントへ向かい DSH の Search and Fetch API プロバイダーが無効化されます。ゲートウェイと公式 Web 検索を併用したい場合は、ゲートウェイのキーを別の環境変数に格納してください。
- DSH ネイティブのサブエージェントにはホストも `subagents` ツールも付与されません。
