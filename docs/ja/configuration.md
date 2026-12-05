# 設定（Configuration）

graftling が読み取るのは、データルート内の任意ファイル `config.yml` と各ランタイム本来のログイン状態のみであり、他製品の設定ファイルを読み取ることはありません。`config.yml` がない場合、すべての子エージェントはホストの設定を引き継ぎ、各ランタイム自身のログインを使用します（概要は [README](../../README.ja.md) を参照してください）。

パースは厳密に行われ、未知のフィールド、重複キー、または型の不一致がある場合は、ファイル名と行番号を示して即座に失敗します。また、すべてのホストは起動時に宣言済みの全接続を検証するため、そのホストに対応するドライバーがないランタイムや、未インストール・未ログインのランタイムが含まれていると、対応するエラーコードで起動に失敗します。正確なスキーマは [`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 3 を参照してください。

<a id="data-root"></a>
## データルート（Data root）

デフォルトでは、すべてのホストのデータルートは `<project>/.agents-control`（`<project>` は Session の作業ディレクトリ）となるため、同じプロジェクト内の各ホストで共有されます。全ホスト共通で別のディレクトリを指定するには、ホスト起動前に環境変数を 1 つ設定します。

```sh
export GRAFTLING_DATA_ROOT=/abs/agents-data   # absolute; created when missing
```

データルートの場所を変更する際は、この方法が推奨されます。ただし、各ホスト固有の設定が明示されている場合はそちらが優先されます。

| ホスト | データルートの決定順（最初に該当したものを使用） |
| --- | --- |
| Claude Code | `configuration --write` が書き出した `<project>/.agents-control/claude-host.json`（`GRAFTLING_CLAUDE_HOST_CONFIG` 経由）内の `root`。マーケットプレイスプラグイン使用時は `GRAFTLING_DATA_ROOT`（`claude-host.json` もそこに保存されます）。いずれもなければ `<project>/.agents-control`（[Claude Code](install/claude-code.md)） |
| Codex | `--directory`、次に `GRAFTLING_DATA_ROOT`、いずれもなければ `<Session cwd>/.agents-control`（[Codex](install/codex.md#local-files)） |
| Pi | `--agents-config` で指定された JSON ファイル内の `root`、次に `GRAFTLING_DATA_ROOT`、いずれもなければ `<project>/.agents-control`（[Pi](install/pi.md#data-root-and-configuration)） |
| DSH | `GRAFTLING_DSH_CONFIG` で指定された JSON ファイル内の `root`、次に `GRAFTLING_DATA_ROOT`、いずれもなければ `<project>/.agents-control`（[DSH](install/dsh.md#data-root-and-configuration)） |
| Google Antigravity | `antigravity-host.json` 内の `root`（`configuration --write` 実行時に `GRAFTLING_DATA_ROOT` が設定されていればそのディレクトリに配置されデータルートにもなり、未設定なら `<project>/.agents-control`）（[Antigravity](install/antigravity.md#generate-the-plugin-files)） |

`GRAFTLING_DATA_ROOT` が指定するのはデータルートディレクトリのみであり、ランタイムごとの子エージェント設定は引き続き各ホスト固有のファイル（`--agents-config`、`GRAFTLING_DSH_CONFIG`、または Codex の `--settings`）に置かれます。通常の環境変数であるため子プロセスにも継承されますが、子エージェントには所有者を指す `GRAFTLING_CONNECTION` が付与されるため、子が独自のホストを起動することはありません。

なお、Pi の子エージェントにはデータルートの読み取りを禁止する必要があるため、Pi の子エージェントを使う場合は作業ディレクトリの外側にデータルートを配置する必要があります（[Pi 子エージェントに必要なツール](install/pi.md#what-a-pi-child-needs)）。

<a id="connections"></a>
## 接続（Connections）

接続（connection）は、ランタイムへの到達方法を定義します。接続の定義は任意であり、定義がない場合、子エージェントはホストの設定とランタイム本来のログインを使用します（DSH の子エージェントについては DSH ホームではなく環境変数のキーが使われます。[後述](#a-dsh-childs-provider-home-and-key)を参照）。`api_key_env` も任意であり、省略時は DSH の `DEEPSEEK_API_KEY` など、そのランタイムがログインに使う環境変数がそのまま維持されます。

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
      - id: claude-sonnet-5-5
        supported_efforts: [low, high]
  deepseek-dsh:
    runtime: dsh
    provider: deepseek-official
    api_key_env: DEEPSEEK_API_KEY
  openrouter-dsh:
    runtime: dsh
    provider: openrouter          # a provider DSH routes through its pi-ai catalog
    api_key_env: OPENROUTER_API_KEY
```

`runtime` は必須です（`claude`、`codex`、`pi`、`dsh`、または `antigravity`。`agy` は自身のログインで動作するため、`antigravity` 接続には `home`、`provider`、`base_url`、`api_key_env` を指定できません）。任意フィールドとして `home`（ネイティブのホームディレクトリ）、`provider`、`base_url`、`api_key_env`（キーの値そのものではなく環境変数名）、`pass_env`（[後述](#what-a-childs-environment-holds)）、`review`（[後述](#review-connections)）、および `models`（省略時は graftling がランタイムへ直接問い合わせるため、`create` に最大 30 秒ほどかかる場合があります）を指定できます。

<a id="claude-connections-with-base_url"></a>
### `base_url` を持つ Claude 接続

`base_url` を指定した Claude 接続（または Claude ホスト設定）では、`api_key_env` の指定も必須です。指定がない場合、個人の Claude 認証情報（環境変数、キーチェーン、`.credentials.json`）でそのエンドポイントへログインしてしまうのを防ぐため、`create`・`models`・ホスト起動のすべてがプロセス起動前に `invalid-config` で拒否します。`api_key_env` を設定すると、子エージェントはそのキーのみを使って `base_url` に接続します。graftling は他の Claude ログイン・ルーティング用変数（`ANTHROPIC_AUTH_TOKEN`、`CLAUDE_CODE_OAUTH_TOKEN`、`ANTHROPIC_CUSTOM_HEADERS`、`CLAUDE_CODE_USE_BEDROCK`/`_VERTEX`/`_FOUNDRY`、およびその他のキー）を除去し、さらに `env` や `apiKeyHelper` から別の認証情報が混入しないようユーザー・プロジェクト・ローカルの Claude 設定ファイルを除外して（`--setting-sources ''`）Claude Code を起動します。graftling 自身の子エージェント設定は引き続き適用されますが、除外された設定元に置かれた `CLAUDE.md` ファイルも Claude Code 側でスキップされる場合があります。`base_url` を持たない接続の挙動は変わりません。

<a id="choosing-a-connection-provider"></a>
### 接続の選択：`provider`

同じランタイムに対して複数の接続が定義されている場合、`create` ではその 1 つを選ぶ `preset` または `provider` の指定が必須となり、省略すると `ambiguous-connection` で失敗します。`provider` はその `provider` 値を宣言しているランタイム接続に一致し、複数のプロバイダーが同じモデル ID を提供している場合の曖昧さも解消します。選択できる対象は `config.yml` で宣言されたものに厳密に限定されており、一致する接続がない `provider` は `invalid-provider` で失敗するため、リクエスト側から任意のキーやエンドポイントを指定することはできません。プリセットと併用する場合、`provider` はプリセット側の接続が宣言するプロバイダーと一致している必要があり、不一致なら `invalid-provider` で失敗します。利用可能な選択肢を確認するには `models` 機能を使用します（以下は 2 つの Pi 接続がある例です）。

```yaml
connections:
  pi-deepseek:
    runtime: pi
    provider: deepseek
    api_key_env: DEEPSEEK_API_KEY
  pi-openrouter:
    runtime: pi
    provider: openrouter
    api_key_env: OPENROUTER_API_KEY
```

```json
{"action": "execute", "feature": "models", "arguments": {"runtime": "pi"}}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "pi", "provider": "openrouter", "model": "your-model",
               "instruction": "Summarize README.md."}}
```

`models` は読み取り専用であり、子プロセスを起動しません。指定ランタイムの接続一覧とそのプロバイダー・モデルをプロバイダー別にグループ化して（`provider` を渡した場合はそのプロバイダーのみに絞り込んで）返します。キーについては環境変数名のみを表示し、値を表示することはありません。また、その接続の子エージェントが起動するときとまったく同じ条件——`home`、`provider`（Pi と DSH は該当プロバイダーのモデルのみを列挙し、Claude と Codex の接続は接続名で分類されます）、キー変数（Claude、`provider` 付きの Pi、および DSH）、`base_url`（Claude と DSH）——で各ランタイムへ問い合わせます。`base_url` またはキー変数を持つ Claude への問い合わせでは、個人のログイン情報がそのエンドポイントへ渡らないよう環境内の他の認証情報は一切渡されず、子エージェントと同様に `api_key_env` のない Claude `base_url` 問い合わせは `invalid-config` で失敗します。宣言済みの接続がないランタイムでは、ネイティブログインが `connection: null` のもとに表示されます。

<a id="a-dsh-childs-provider-home-and-key"></a>
### DSH 子エージェントのプロバイダー・ホーム・キー

- **プロバイダー（Provider）。** デフォルトは DSH の `deepseek-official`（`llm-deepseek` 行）です。それ以外の `provider` は、インストール済み DSH の pi-ai カタログに含まれるもの——`openrouter`、`opencode-go`、`opencode` など（DSH 0.2.2-rc.5 では約 40 種類）——である必要があり、graftling が Node 経由で照会します。子エージェントはその DSH `llm-pi-ai` ルート上で、接続で必須指定された `api_key_env` のキーのみを使って動作します。DSH が環境変数から自動的にプロバイダーのキーを探し出すのを防ぐため、`api_key_env` が未指定の場合や DSH がそのプロバイダーを提供していない場合は、`create`・ホスト起動・`discover_models` のいずれも拒否します（`invalid-config`、または `discover_models` からの `ValueError`）。`models` には `openai/gpt-4.1-nano` のような該当プロバイダーのモデル ID を指定します。個人の DSH 環境で設定したプロバイダーは、接続で明示された場合にのみ使用されます。
- **ホーム（Home）。** `home` を指定しない場合、各子エージェントは graftling が生成する分離された DSH ホーム（DSH 公式バンドルと graftling のパッチからなるプロファイルのみを持ち、ログイン情報を含まないディレクトリ）で動作するため、個人の `~/.dsh` や `.credentials.yaml` は使われません。`home` を設定すると `DSH_HOME` がそのディレクトリを指し、同じパッチが適用されます。
- **キー（Key）。** ホストの環境変数から読み取られます。`api_key_env` がなければ子エージェントは `DEEPSEEK_API_KEY` を保持し、指定があればその変数のみを受け取って DSH がそれを読み取ります（未設定または空の場合は `RUNTIME_CREDENTIAL_MISSING` で失敗します）。`DEEPSEEK_BASE_URL` と `DEEPSEEK_SEARCH_BASE_URL` は子エージェントの環境から除去されます。
- **別プロバイダー利用時の Web 検索。** DSH の Web 検索は `DEEPSEEK_API_KEY` を使って DeepSeek ルート経由で行われますが、DeepSeek 以外の子エージェントはそのキーを持たないため、接続の `pass_env` に `DEEPSEEK_API_KEY` を追加しない限り Web 検索は失敗します。Web 取得（fetch）はキー不要のためそのまま動作します。
- **`base_url`。** 別プロバイダーでは、DSH カタログのプロトコルを維持したままカタログ内のアドレスのみを `base_url` で置き換えます。`deepseek-official` ではアドレスのみを置き換えるため、エンドポイントが同じ API を提供している必要があります。URL はユーザー・パスワード・クエリ・フラグメントを含まない `http` または `https` でなければならず、違反すると `ROLE_CONFIG_INVALID` で拒否されます。この場合、モデルはカタログから読むのではなく DSH に直接宣言されます。また、デフォルトのキーを使うと Web 検索も同じアドレスへ向かい DeepSeek Search and Fetch 行が無効化されるため、ゲートウェイと公式 Web 検索を併用したい場合はゲートウェイのキーを別の環境変数に分けてください。

これらのルールは、自動テストおよびインストール済み DSH 0.2.2-rc.5 に対する graftling の起動準備処理（モデルターン自体は未実行）によって検証されています。いずれかのプロバイダーでこれらの設定元のみを使った実機 DSH 子エージェントのモデルターン実行、および `pass_env` に `DEEPSEEK_API_KEY` を入れた別プロバイダーでの Web 検索は、まだ実機では未実行です。なお、DSH 自身が子エージェントの作業ディレクトリ内の `.env` や、`home` 指定時にはそのホーム内の `.credentials.yaml`・`.env`・DSH 認証ストアのログイン情報を読み取る場合があります（graftling 側はファイルの存在確認のみを行います）。

<a id="what-a-childs-environment-holds"></a>
## 子エージェントの環境変数に渡される内容

子エージェントが受け取るのは、自身の接続に対応するキーのみです。名前から認証情報と判定される他のすべての環境変数——具体的にはアンダースコア区切りのパート末尾が `KEY`、`TOKEN`、`SECRET`、`PASSWORD`、または `CREDENTIAL` で終わる変数（`HF_TOKEN`、`AWS_SECRET_ACCESS_KEY`、`PGPASSWORD` など）——はホスト側に留められます。`PATH` や `HOME` といった通常の変数はそのまま引き継がれます。`api_key_env` を持たない接続ではそのランタイムがログインに使う変数が保持され、ネイティブのログインファイルにも手は加えられません。レビュアー用のキーが審査対象の子エージェントに渡されることは決してなく、また宣言の有無にかかわらず、いかなる子エージェント・子 MCP サーバー・Codex ツールシェルにも Google Antigravity の環境変数（`ANTIGRAVITY_*`）が渡されることはありません。このルールは `graftling.child_environment` によって実装されています（[`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 3.1）。

別の環境変数を子エージェントへ渡したい場合は、`pass_env` に変数名を宣言します（モデル側から `create` を通じて変数を要求することはできず、拒否されます）。

```yaml
pass_env: [GH_TOKEN]              # a child with no connection
connections:
  work-claude:
    runtime: claude
    api_key_env: WORK_KEY
    pass_env: [GH_TOKEN]          # this connection's children; replaces the list above
```

レビュアーのキーを宣言しても子エージェントには渡されません。別のキーを指定した接続の DSH 子エージェントで公式 Web 検索を使いたい場合は、`DEEPSEEK_API_KEY` を宣言してください。

なお、環境変数のフィルタリングは、モデルがディスク上の到達可能なファイルを直接読み取ることを防ぐものではありません。以下の 3 つのケースは保護対象外です。

- **自分のシェルから起動したトップレベルホスト：** ホスト自身はシェルの環境変数をそのまま継承します。
- **子エージェント自身のキー：** 子エージェントは自分に割り当てられたキーを読むことができます。
- **読み取り可能な平文ファイル：** `~/.zshrc` やそこから読み込まれるファイル、およびそれらを再読み込みするシェル。Pi と DSH のシェルはこれらを再読み込みせず、DSH は自身のシェルからも認証情報らしき名前の変数を除去します。Claude Code のシェル挙動は未観測ですが、任意の `zsh` プロセスは `~/.zshenv` を読み込むものと考えてください。

また、このルールは変数名に対してパターンマッチするため、URL 内に埋め込まれた認証情報は検出されません。SSH 経由の Git 操作に必要な `SSH_AUTH_SOCK` もそのまま保持されます。正確な規則は [`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 3.1 を参照してください。

<a id="a-codex-childs-shell"></a>
### Codex 子エージェントのシェル

Codex はツールシェル内で dotfiles を再読み込みし、その結果を平文で `$CODEX_HOME/shell_snapshots` に書き出します。情報漏洩を防ぐため、graftling はすべての Codex 子エージェントにおいて初回起動時と再開時の双方で Codex の `shell_environment_policy` を設定し、認証情報名の変数を除外します。これにより、`~/.zshrc` やそこから source されるファイル内の export は、`[[ -o interactive ]]` のガード有無にかかわらずシェルにもスナップショットにも残りません（Codex 0.164.0 で確認済み）。ただし、以下の注意点があります。

- `~/.zshenv` は Codex が環境を初期化した後に実行されるため、そこでの export はシェルに到達します。
- `~/.zprofile` と `~/.zlogin` は、スナップショット作成前に起動するシェルがログインシェルであるため実行されます。スナップショット自体からは除外されますが、これらのファイルにはキーを書かないでください。
- dotfiles 自体は実行されるため、ファイル内のコマンドは動作し、シェルに残る変数から認証情報名がフィルタリングされるだけです。また、モデルがファイル自体を読み取ることも可能です。
- glob パターンでマッチできない変数名——具体的には Git の `GIT_CONFIG_KEY_0` を壊さないためにブロック対象外としている `MY_KEY_2` のような「中間の `KEY` セグメントの直後に数字が続く名前」——は、親からの継承時には除去されるものの、dotfiles 内で export された場合はすり抜けます。
- 過去の実行でネイティブホームの `shell_snapshots` に残った古い平文スナップショットを graftling が削除することはありません。

このポリシーが適用されるのはツールシェルのみです。Codex 本体プロセスはモデルアクセス用に子エージェントのキーを保持しつつ、子のシェルからは隠蔽します。Codex の子エージェントでは、glob で単一の変数名だけを例外扱いできないため、宣言された認証情報変数名が Session パラメータとして Codex へ渡されます。graftling はそれをどこにも書き出しませんが、Codex がターン中に Session ロールアウトへ書き出すかどうかは未検証です。ホームの `config.toml` に既存の `shell_environment_policy` がある場合は保持され、`set` や他のフィールドを壊さずに `exclude` リストへの追記のみを行います。

<a id="models-and-permission-modes"></a>
## モデルと権限モード

`model` は既知の候補でなければならず、graftling が黙って別モデルに差し替えることは決してありません。セーフガードによるフォールバックなどでランタイムが異なるモデルで応答した場合、子エージェントは `RUNTIME_REQUEST_FAILED` を伴う `failed` で終了し、`last_result.error` に要求モデル・観測モデル・理由が記録されます。

唯一の明示的な例外は、`haiku` のような Claude のモデルエイリアスです。Claude はこれをカタログ記載の完全な ID（`claude-haiku-5-5` など）で起動することがあり、その場合 `model` には要求されたエイリアスが残り、`status` の `resolved_model` に完全な ID が報告されます。最初から完全な ID を直接指定することも可能です（[`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 2 ルール 5）。

また、Claude の子エージェントは `permission_mode` で要求したものとは異なる権限モードで動作する場合があります。`auto` の代わりに `default` になる（Claude の確認頻度が増える）といったより狭い権限モードであれば完了は許可され、`status` の `permission_mode` に最新の実行における両方のモードが報告されます。より広いモードや未知のモードになった場合は `RUNTIME_REQUEST_FAILED` で失敗します（[`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 4.1）。その他の全エラーコードは [`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 1.2 を参照してください。

<a id="presets"></a>
## プリセット（Presets）

プリセットは再利用可能な設定セットを定義します。`create` 呼び出し時に `runtime` とあわせて `preset` を渡します。

```yaml
connections:
  work-claude:
    runtime: claude
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
  quick-codex:
    runtime: codex
    reasoning_effort: low
```

各プリセットには `connection` または `runtime` のどちらか一方のみを指定します（両方は指定できません）。`create` で明示的に `model` や `reasoning_effort` を渡す場合、プリセット側の値と一致していなければならず、異なる値を渡すと上書きではなくエラーになります。

<a id="archive"></a>
## アーカイブ（Archive）

```yaml
save_normalized_sessions: true
backfill_history: false
```

`save_normalized_sessions: true` を有効にすると、全ランタイムのすべての実行が `<data root>/sessions/<sha256 of the Session ID>/session.jsonl` に正規化済み Session ログを書き出します。デフォルトは `false` であり、オフに切り替えると既存ファイルを残したまま以降の保存を停止します。フォーマットの詳細は [`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 1.5 を参照してください（`read_session` でパースできます）。

`session_read` 機能を使うと、`agent` または `session` を指定して自身・祖先・子孫のアーカイブ済み Session を読み取れます。イベントのスライス取得（`start` と `stop`、デフォルトは末尾 5 件）、`content` によるフィルタリング（デフォルトは会話テキスト、`tools` / `all` も選択可）、および一致位置を返すキーワード `search` に対応しています。認証情報はマスク（redact）されます。利用には `save_normalized_sessions` が有効である必要があります。

<a id="review-connections"></a>
## レビュー接続（Review connections）

サードパーティプロバイダー経由などでランタイム本来の承認機構が存在しない、または利用できない場合は、接続に `review` を宣言します。graftling が自動的に推測することはなく、`review` の設定自体が「ネイティブ承認に頼れない」というユーザーからの明示的な宣言になります。`review` のない接続はネイティブ承認を維持し、レビュアーを呼び出すことはありません。

```yaml
connections:
  gateway-claude:
    runtime: claude
    review: local-review
  gateway-pi:
    runtime: pi
    review: own-script
reviewers:
  local-review:
    base_url: http://127.0.0.1:1234/v1
    model: tuned-reviewer
    timeout_seconds: 20
  own-script:
    command: [/absolute/reviewer, --strict]
    timeout_seconds: 30
```

レビュアーには、チャット補完エンドポイント（`base_url`、`model`、および任意の `api_key_env`・`json_mode`・`timeout_seconds`）またはローカルプロセス（`command` および任意の `timeout_seconds`）を指定できます。レビュアーは `{"decision": "allow" | "deny" | "escalate", "reason": "..."}` の形式で応答する必要があります。呼び出しの実行が許可されるのは `allow` のみであり、不正な応答や失敗を含むそれ以外の結果はすべて直属の親へエスカレーションされます。判定スキーマは [`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 6 に記載されています。

`allow` が返っても、子エージェントのネイティブ権限モード自体は変わりません。`permission_mode: default` の Claude 子エージェントでは許可された呼び出しに対しても Claude 自身の確認プロンプトが出ることがありますが、同じツールと入力を指している場合に限り graftling が自動で 1 度だけ応答します。`blocked_path` を含むプロンプト、サンドボックス外での実行要求、または入力を変更するプロンプトは、通常の権限リクエストとして直属の親へエスカレーションされ、`reply` で応答することになります。

`create` は起動時に無害なリクエストでレビュアーを 1 度だけ疎通確認（プローブ）します。このプローブに失敗すると、`create` はエージェントを記録せずに原因を添えて即座に `review-unavailable` で失敗します。レビュアーが子エージェント自身のプロバイダーへフォールバックすることは決してありません。

レビュー対象外となるのは、その子エージェント用として登録されたサーバー上の `subagents` ツールのみです。別の MCP サーバー上の同名ツールを含め、それ以外のすべてのツールはレビュー対象となります。
