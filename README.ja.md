# Graftling

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語**

**ランタイム非依存の階層型マルチエージェント・オーケストレーション**

Graftling は、Claude Code、Codex、Pi、DeepSeek Harness (DSH)、または Google Antigravity 上のメインエージェントが、単一のツール `subagents` を通じて子エージェントを起動・制御できるようにするライブラリです。各子エージェントは Claude Code、Codex、Pi、DSH、または Google Antigravity（`agy acp`）上で動作し、それぞれの環境で自身のネイティブセッション（Session）を保持します。

`graftling` 配布パッケージには、`graftling` Python パッケージ本体と 2 つのコマンド（`subagents` および `subagents-mcp`）が含まれます。[Apache License, Version 2.0](LICENSE) のもとで提供されています。

![単一の subagents ツールによるランタイム横断の階層型エージェントツリー](docs/assets/01-cross-runtime-tree-blueprint.svg)

<a id="how-it-works"></a>
## 仕組み

<a id="cross-runtime-agent-trees-with-stateful-native-sessions"></a>
### ステートフルなネイティブセッションを備えたランタイム横断のエージェントツリー

Graftling は 5 つのランタイムにわたり、段階的に機能を呼び出せる共通の `subagents` エンベロープ（`discover` -> `describe` -> `execute`）を公開します。親エージェントは設定された任意のランタイム上で子エージェントを起動し、`standby` 状態の子を既存のネイティブセッションのまま `send` や `resume` で継続実行させ、さらに子エージェント自身に孫エージェントを起動・調整させることができます。通知や実行結果は常に各子エージェントの直属の親へ厳密にルーティングされます（どのホスト×子の組み合わせや機能が実機ホストで確認済みで、どれが自動テストのみの検証かについては[対応状況と制限事項](docs/ja/status-and-limits.md)を参照してください）。

<a id="verified-caller-identity-ask_parent--permission-relay"></a>
### 呼び出し元 ID の検証、`ask_parent`、および権限リレー

メインエージェントは **ホスト（host）**——graftling をアタッチした自身のランタイム——の内部で動作します。ホストはすべての子エージェントを所有して `subagents` への呼び出しを処理し、子エージェントは自身を作成した親へ結果を返します。`subagents` コマンドと `subagents-mcp` サーバーはいずれも、呼び出し元プロセスを所有するホストへリクエストを転送するだけの窓口です。通常のシェルから直接 `subagents` を実行したり、別の MCP クライアントに手動で `subagents-mcp` を登録したりしても、すべてのリクエストは `authority-denied` で失敗します（プラットフォーム固有の検証仕様については [Windows](docs/ja/windows.md) を参照）。まずはホストをアタッチすることが最初のステップであり、ツールの登録はホストが自動で行います。

カスタムレビュアーを設定しない場合、Graftling はランタイムのネイティブ承認プロンプトを直属の親へ中継します。実行中の子エージェントは `ask_parent` を使って（最大 `timeout_seconds` の間）一時停止し、直属の親に判断やリソースを仰ぐことができます。また、ネイティブのツール権限プロンプトが発生すると `wait` が早期に返るため、親は `requests` を確認して `reply` で 1 度だけ応答できます（要求された範囲より広い権限付与は拒否されます）。ネイティブ承認が利用できない環境では、宣言済みの [`review` 接続](docs/ja/configuration.md#review-connections)に問い合わせることで、レビュアーの API キーを子エージェントの環境から隔離したまま判定を行えます。`interrupt` は子エージェントの停止を要求して `termination_confirmed` を報告し、ホスト終了時にはそのホストプロセスが所有する実行を最大 10 秒以内に停止させ、停止を確認できなかったものは `stop-unconfirmed` として報告します（[詳細と制限事項](PUBLIC_API.md#4-parent-child-traffic)、[実機確認とテスト検証の区別](docs/ja/status-and-limits.md)）。

![検証済みのホスト所有権、親への対話要求、権限リレー、および上限時間付き停止](docs/assets/02-hierarchy-and-approvals-blueprint.svg)

<a id="optional-unified-session-trace--session_read--rl--opd-schema"></a>
### 統合セッショントレース（任意）— `session_read` と RL / OPD スキーマ

`config.yml` で `save_normalized_sessions: true` を設定すると、実行履歴が **Session v5** 形式で `<data root>/sessions/<sha256 of the Session ID>/session.jsonl` に書き出されます（[インターフェース仕様](PUBLIC_API.md#15-data-root-and-normalized-session-archive)、[ランタイム別の対応状況](docs/ja/status-and-limits.md)）。

- **ネイティブ順序の保持と認可付きの `session_read`**：ランタイムが記録した順序のままイベントを保持し（外側の通知タイムスタンプで並べ替えることはありません）、`native` の出所情報、明示的な `missing` 理由、フォーク時のプレフィックス切断、コンテキスト圧縮境界、重複のない非キャッシュ入力・キャッシュ読み取り・キャッシュ書き込みトークン数（`reasoningTokens` は `outputTokens` の内数）、および `encrypted` ブロックを保存します。`session_read` を通じて、呼び出し元は自身・祖先・子孫のアーカイブ済み Session を、認証情報がマスクされた状態でスライス取得または検索できます。
- **RL および On-Policy Distillation (OPD) 観測値向けの検証済みスキーマ**：`graftling.sessions.protocol` は、追記専用の `score` イベント（`native`、`recomputed`、`supplemented`）、`logprobs` イベント（0 始まりの `position`、`tokenId`、UTF-8 バイト単位の `span` で整列された `raw`、`temperature`/`topP`/`topK` 付きの `sampled`、または `unspecified`）、`derived` イベント（`encrypted` ブロックを置き換えることなく `context` イベントを参照する後続モデルからの `supplemented` 仮説）、およびバージョン管理された `extra_fields` 名前空間（`create` の `extra_fields` またはプログラム上のアーカイブフックで付与）を定義・検証します。ランタイムのコレクターが実行イベントを記録し、外部の評価器・報酬関数・蒸留パイプラインがプロトコル検証済みの Session v5 イベントとして `score`、`logprobs`、`derived` の観測値を追記できます。

![session_read、RL、および On-Policy Distillation 向けの統合 Session v5 アーカイブ（任意）](docs/assets/03-unified-session-rl-opd-blueprint.svg)

<a id="runtime-support"></a>
## ランタイム対応状況

| ランタイム | 親ホスト（macOS & Linux） | 親ホスト（Windows） | 子エージェント（macOS & Linux） | 子エージェント（Windows） |
| --- | --- | --- | --- | --- |
| Claude Code | 対応：生成プラグインファイルまたはマーケットプレイスプラグイン | 対応：生成プラグインファイルのみ | 対応 | 非対応：OS サンドボックスがないため |
| Codex | 対応：ヘッドレス親コマンド | 対応 | 対応 | 対応 |
| Pi | 対応：Pi 拡張機能 | 対応 | 対応（[サンドボックス用ツール群](docs/ja/install/pi.md#what-a-pi-child-needs)が必要） | 非対応：サンドボックス（`srt`）がアルファ版のため |
| DSH | 対応：DSH プラグイン | 対応 | 対応 | 対応 |
| Google Antigravity | 対応：ワークスペースプラグイン。macOS の `agy` CLI で実機確認済み（2.0 アプリと IDE は未試行） | 未試行 | 対応（`agy acp` として動作）。実機 `agy acp` へのプロトコル調査に基づくスタブテストのみ | 未試行（エミュレーション下でコマンドライン組み立てのみ確認） |

すべての「ホスト × 子エージェント」の組み合わせが実機ランタイムで実行されているわけではありません。どの機能が実機ホストで観測済みで、どれが自動テストのみの検証かについては、[対応状況と制限事項](docs/ja/status-and-limits.md)に一覧化しています。

<a id="install"></a>
## インストール

<a id="let-your-agent-install-and-attach-it"></a>
### エージェントにインストールと接続を任せる

Graftling は設定時にログイン情報や API キーを一切読み取らず、コピーも保存もしません（`config.yml` 内の `base_url` や `api_key_env` も任意のオーバーライド項目です）。あらかじめ Claude Code、Codex、Pi、DSH、または Antigravity 側でサインインやプロバイダ追加だけ済ませておけば、普段使っているエージェントに次のプロンプトを渡すだけでインストールとホスト接続を任せられます。

```text
https://github.com/LUOXIAO92/graftling（README.md と docs/install/ 内の現在のホスト向けガイド）を読み、
`uv tool install --managed-python` で graftling をインストールし、このワークスペース向けにホスト連携を生成またはアタッチして、
最後に私が手動で行うリロードやワークスペース信頼の確認ステップだけ教えてください。
```

<a id="manual-cli-steps"></a>
### 手動での CLI 手順

[uv](https://docs.astral.sh/uv/) を使い、GitHub から直接 graftling を 1 つインストールします（graftling は PyPI には公開されていません）。

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
"$(uv tool dir --bin)/subagents" --help
```

タグを省略すると、リリース時のみ更新されるデフォルトの `main` ブランチからインストールされます。特定のリリースに固定する場合は `"git+https://github.com/LUOXIAO92/graftling.git@v<version>"` のようにタグを付与してください。`--managed-python` を渡すことで uv 管理下の Python 3.12 以上のインタープリタ上に環境が構築され、Conda やシステム Python の変更から隔離されます。

タグ固定なしの環境をアップグレードするには `uv tool upgrade graftling` を実行します。タグ固定の環境は指定タグのまま維持されるため、別タグへ切り替える際は `--reinstall` を付けて `uv tool install` を再実行してください。インストール先パスは変わらないため、DSH や Pi のプラグインもそのまま同じ場所を参照し続けます（ホスト固有の追加アップグレード手順については各ホストガイドを確認してください）。

- `AGENTS_PYTHON` はガイド内のコマンドを簡潔に書くためのシェル変数にすぎず、graftling 自身がこの変数を読むことはありません。Windows ではインストール環境の Python は `<uv tool dir>\graftling` 配下の `Scripts\python.exe` に配置されます。
- `GRAFTLING_PYTHON` はホストプラグインが実行する Python を指定する環境変数です。Claude Code のマーケットプレイスプラグインでは必須ですが、Pi と DSH のプラグインは自身のインストール環境の Python を自動検出します。
- [GraphTraj](https://github.com/LUOXIAO92/graphtraj) のように graftling に依存するパッケージは、自身の環境内に graftling をインストールします。二重にインストールせず、その環境の Python を使用してください。

各ランタイムのインストールとサインインはユーザー自身で行ってください（graftling が認証情報をコピーすることはありません）。そのうえで、使用するホストをアタッチします。

| メインエージェントの実行環境 | ガイド | アタッチ方法 |
| --- | --- | --- |
| Claude Code | [claude-code.md](docs/ja/install/claude-code.md) | `"$AGENTS_PYTHON" -m graftling.claude.host configuration --write` でプロジェクトプラグインファイルを生成するか、`graftling` マーケットプレイスプラグインを使用 |
| Codex | [codex.md](docs/ja/install/codex.md) | ヘッドレス親として `"$AGENTS_PYTHON" -m graftling.codex.host` を実行（プラグインなし） |
| Pi | [pi.md](docs/ja/install/pi.md) | インストール環境の `graftling/pi` ディレクトリに対して `pi install` を実行するか、単発実行なら `-e` を渡す |
| DSH | [dsh.md](docs/ja/install/dsh.md) | インストール環境の `graftling/dsh` ディレクトリに対して `dsh plugin add` を実行するか、単発実行なら `--patch` を渡す |
| Google Antigravity | [antigravity.md](docs/ja/install/antigravity.md) | `"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --write` でワークスペースプラグインを生成（子エージェントは `agy acp` を実行） |

Windows で利用する場合は、先に [Windows](docs/ja/windows.md) をお読みください。

<a id="use-the-tool"></a>
## ツールの使い方

メインエージェントに `subagents` ツールを使うよう指示します。モデルからは `mcp__graftling__subagents`（Claude Code マーケットプレイスプラグイン使用時は `mcp__plugin_graftling_subagents__subagents`）として見えます。リクエストは機能一覧の取得から実行まで 3 段階のアクションを取ります。

```json
{"action": "discover"}
{"action": "describe", "feature": "create"}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "codex", "instruction": "Summarize README.md.",
               "name": "reader", "model": "your-model", "reasoning_effort": "low"}}
```

`discover` は利用可能な機能を列挙し、`describe` は指定した機能の入力スキーマを返し、`execute` が機能を実行します。

| 機能（Feature） | 動作内容 |
| --- | --- |
| `create` | 子エージェントを起動します。`runtime` と `instruction` が必須で、`name`、`preset`、`provider`、`model`、`reasoning_effort`、`workspace`、`extra_fields`、`configuration` を受け付けます（独立ホストでは `configuration` は常に `invalid-config` で拒否されます） |
| `models` | 指定ランタイムの[接続（connections）](docs/ja/configuration.md#connections)と利用可能なモデルを読み取り専用で一覧表示します。`runtime` が必須です |
| `status` | 1 つの子エージェント（`agent` 省略時は可視範囲のすべての子エージェント）の状態を表示します |
| `wait` | 必須の `timeout_seconds` を上限として子エージェントを待機します。未応答のリクエストが発生した場合は早期に返ります |
| `send` | 子エージェントにメッセージを送り、standby 状態であれば継続実行させます |
| `interrupt` | 子エージェントの現在の作業を中断します |
| `resume` | 子エージェントをネイティブ Session のまま継続させます。standby 状態の場合は `message` が必須です |
| `requests`, `reply` | 子エージェントの権限リクエストを一覧表示し、各リクエストに 1 度だけ応答します |
| `retire` | 子エージェントを恒久的に終了させます |
| `ask_parent` | 子エージェント側から呼び出し、親に判断やリソースを尋ねて応答を待機します |
| `session_read` | 自身・祖先・子孫のアーカイブ済み Session を読み取ります（[詳細](docs/ja/configuration.md#archive)）。`save_normalized_sessions` の有効化が必要です |

指定された `model` が黙って別モデルに置き換えられることは決してありません（[モデルと権限モード](docs/ja/configuration.md#models-and-permission-modes)を参照）。エラーコードの一覧は [`PUBLIC_API.md`](PUBLIC_API.md) セクション 1.2 に記載されています。ホスト内部では、ホストが起動したプロセスから `subagents '{"action":"discover"}'` のように CLI 経由で同じ JSON ペイロードを送信することもできます。

<a id="configuration"></a>
## 設定

デフォルトでは、すべての子エージェントはホストの設定を引き継ぎ、各ランタイム自身のログイン状態を使用します。そのランタイム側ですでにサインインやプロバイダ追加を済ませていれば、キーを移し替えることなくそのまま呼び出せます（`base_url` や `api_key_env` は任意のオーバーライド項目であり、`config.yml` の作成自体もエージェントに任せられます）。ルーティング、プリセット、またはセッションのアーカイブをカスタマイズするには、データルート（デフォルトは `<project>/.agents-control`、またはホスト起動前に絶対パスを設定した `GRAFTLING_DATA_ROOT`）に `config.yml` を配置します。

以下は、接続を 1 つとプリセットを 1 つ定義する最小限の `config.yml` です。

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
```

これにより、`create` で `{"runtime": "claude", "preset": "careful", ...}` のように選択できるようになります。各ホストのデータルート、接続ルール、子エージェントの環境変数フィルタリング、プリセット、Session アーカイブ、およびレビュアーの詳細については[設定（Configuration）](docs/ja/configuration.md)を参照してください。数週間にわたる作業でローカルのタスクグラフ、タスクワークツリー、成果物の検収と統合、プロジェクト・ワールドラインも必要になる場合は、自身の環境とホスト設定に Graftling を同梱している [GraphTraj](https://github.com/LUOXIAO92/graphtraj) をインストールしてください。

![デフォルトのゼロ設定ホスト、任意の config.yml プリセット、または GraphTraj 同梱構成](docs/assets/04-zero-config-to-presets-blueprint.svg)

<a id="core-limits"></a>
## 主な制限事項

- `antigravity` の子エージェントはユーザー自身の agy ログインを使って公式の `agy acp` を実行します（graftling がそのログイン情報に触れることはありません）。現在はスタブテストでの検証のみです。実機の `agy acp` で確認された挙動については [Antigravity ガイド](docs/ja/install/antigravity.md#antigravity-as-a-child-agy-acp)を参照してください。
- Antigravity ホストが処理するのは、その `agy` セッションにおける最初の会話のみです。ネイティブサブエージェントや 2 つ目以降の会話は拒否されます。
- Antigravity ホストはアイドル状態の会話を `agentapi send-message` で起こして通知を届けますが、現時点ではスタブでのみ検証されています。実機の `agy` はホストに `agentapi` を渡さないため、`configuration --write` が `~/.gemini/config` に追加する管理対象 Sidecar（または `--no-sidecar` 指定時に会話へ実行を促す 1 回限りの `register-agentapi` コマンド）がメモリ上で引き渡します。引き渡し前やプッシュ失敗時でも、通知は `wait`、`status`、または次の `subagents` 結果で受け取れます。
- `create` で `workspace` を設定しても子エージェントの作業ディレクトリを絞り込むだけであり、それ自体がサンドボックス境界を作るわけではありません。
- 子エージェントは起動時と同じランタイム上でのみ継続できます。異なるランタイム間でネイティブ Session を互換利用することはできません。
- 子エージェントには自身の接続の認証情報のみが渡されますが、環境変数のフィルタリングによってディスク上の到達可能なファイルをモデルが読み取ること自体は防げません。
- Windows では Claude と Pi の子エージェントは拒否され、graftling の呼び出しも MCP ツール経由のみに制限されます（ランタイムのシェルツールからは呼び出せません）。

完全な一覧については、[対応状況と制限事項](docs/ja/status-and-limits.md#known-limits)および [Windows](docs/ja/windows.md#known-limits) を参照してください。

<a id="documentation"></a>
## ドキュメント

- ホスト別ガイド：[Claude Code](docs/ja/install/claude-code.md)、[Codex](docs/ja/install/codex.md)、[Pi](docs/ja/install/pi.md)、[DSH](docs/ja/install/dsh.md)、[Google Antigravity](docs/ja/install/antigravity.md)
- [設定（Configuration）](docs/ja/configuration.md)：データルート、接続、子エージェントの環境変数、モデル、プリセット、アーカイブ、レビュアー
- [Pi 子エージェントに必要なツール](docs/ja/install/pi.md#what-a-pi-child-needs)：必須のサンドボックス用ツール群
- [Windows](docs/ja/windows.md)：前提条件、ホスト別の注意点、制限事項
- [対応状況と制限事項](docs/ja/status-and-limits.md)：実機ホストでの確認状況と既知の制限
- [`PUBLIC_API.md`](PUBLIC_API.md)：安定インターフェース仕様とバージョニング規則
- [`CHANGELOG.md`](CHANGELOG.md)：変更履歴
- [`AGENTS.md`](AGENTS.md)：リポジトリ構成とコントリビューター向けドキュメント規約

<a id="development"></a>
## 開発

ソースコードは `src/graftling` にあり、wheel にはソースとともに `PUBLIC_API.md` および各ホストガイドが同梱されます。テストを実行するには `python -m pip install -e . pytest` の後に `python -m pytest` を実行してください。
