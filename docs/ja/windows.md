# Windows

graftling はネイティブ Windows 上で動作します。すべての実機検証には Windows Server 2022 x64 を使用しており、他のバージョンの Windows は未試行です（概要は [README](../../README.ja.md) を参照してください）。

| ランタイム | Windows 上のホストとして | Windows 上の子エージェントとして |
| --- | --- | --- |
| Claude Code | 対応（`configuration --write` のみ。マーケットプレイスプラグインは非対応） | 非対応：Windows 版 Claude Code には OS サンドボックスがないため、`create` は `unsupported-runtime` で失敗 |
| Codex | 対応（`graftling.codex.host` 経由） | 対応 |
| Pi | 対応（Pi 拡張機能経由） | 非対応：Pi の子エージェントは Windows 対応がアルファ版の `srt` 内でのみ実行する仕様のため、`create` は `unsupported-runtime` で失敗 |
| DSH | 対応（DSH プラグイン経由） | 対応 |
| Google Antigravity | 未試行（[Antigravity](install/antigravity.md#windows)） | 未試行：macOS 上での Windows エミュレーション下で `agy.cmd` ランチャー向けのコマンドライン組み立てのみ確認 |

Windows 実機ホストでの確認実績：Claude Code（2.1.314）、Pi（1.4.0）、DSH（0.2.2-rc.5）の各ホストが DSH 子エージェントを作成して応答を受け取ったこと、Claude Code ホストが Claude 子エージェントを拒否し Pi ホストが Pi 子エージェントを拒否したこと、および Codex 親ホストが MCP ツール経由で Codex 子エージェントを作成し、その子のツール実行・停止・引き継ぎが動作したこと（Codex 0.172.0）を確認しています。その他の「ホスト × 子エージェント」の組み合わせは Windows 実機では未実行です。

<a id="prerequisites"></a>
## 前提条件

- **開発者モード（Developer Mode）**（設定 > システム > 開発者向け）、または管理者権限。各ランタイムの Trace エントリはネイティブ Session ファイルへのシンボリックリンクです。Windows アカウントにシンボリックリンク作成権限がない場合、ランタイム起動時に `runtime-unavailable`（`"<Runtime> needs symbolic links, which this Windows account cannot create. Turn on Windows Developer Mode (Settings > System > For developers) and start again."`）で失敗します。
- **uv**（[README](../../README.ja.md#install) 記載の `uv tool install --managed-python` コマンドで graftling をインストールしたもの）。実機検証では PowerShell から uv 管理下の CPython を使ってこのコマンドを実行しました。Windows ではインストール環境の Python 実行ファイルは `bin/python` ではなく `<uv tool dir>\graftling` 配下の `Scripts\python.exe` になるため、各ガイドで `$AGENTS_PYTHON` と書かれている箇所にはこのパスを使用してください。なお、ガイド内の POSIX シェル向けコマンド行をそのまま Windows 上で実行する検証は行っていません。
- **Git for Windows。** 実機検証では Git for Windows 2.47.1 をインストールした状態で実行しました。Claude Code のセットアップではシェル用に推奨されており、Pi も公式ドキュメント上 Git Bash または PowerShell でツールを実行します。未導入での動作は未試行です。
- **Node.js**（npm パッケージである Pi と DSH 用。DSH 0.2.2-rc.5 は Node 24.9 以降を要求します）。実機検証では Node 24.22.3 で `npm install -g` を使用したところ、グローバルパッケージのインストールスクリプトがスキップされました（`npm warn install-scripts`）。その結果、`dsh plugin add` が呼び出す `pnpm` は応答前に自身のパッケージディレクトリ内でスキップされた `node install.js` を手動実行する必要がありましたが、DSH 本体はスクリプトがスキップされたままでも動作しました。これは pnpm 12.21.0・Pi 1.4.0・DSH 0.2.2-rc.5 の 1 台のホストで観測された挙動であり、他の npm バージョンや設定は未試行です。
- **対話型ログオンセッション（interactive logon session）。** Codex のツールは OpenSSH セッションなどの非対話型ログオン下では失敗します（[後述](#codex-needs-an-interactive-logon)）。Claude Code・Pi・DSH の実機実行でも対話型コンソールセッションを使用しており、他のログオン種別は未試行です。

<a id="per-host"></a>
## ホスト別の注意点

- **Claude Code：** プラグインファイルを生成し（[ガイド](install/claude-code.md#generate-the-plugin-files)）、プロジェクトに対する Claude Code のフォルダ信頼プロンプトを承認してください（プリントモードでも同様に信頼が必要です。[起動方法](install/claude-code.md#start-it)を参照）。マーケットプレイスプラグインは使用しないでください（[後述](#claude-code-hosts-only-through-generated-plugin-files)）。
- **Codex：** Codex 内からは必ず MCP ツール経由でのみ graftling を呼び出してください（[後述](#codex-sandboxed-commands-cannot-reach-the-host)）。
- **Pi：** Pi 拡張機能はホストとして動作しますが、Pi の子エージェントは拒否されます。
- **DSH：** `--patch` を使う場合は、`file:` URL でプラグインを参照してください（[ガイド](install/dsh.md#local-files---patch-for-one-invocation)）。Windows ではプラグインは venv のベースインタープリタを直接起動します（[使用する Python](install/dsh.md#which-python-the-plugin-runs)）。
- **すべてのホスト共通：** graftling は必ず MCP ツール経由で呼び出してください。ランタイムのシェルツールから実行したコマンドは拒否されます（[後述](#a-runtimes-shell-tool-cannot-call-graftling)）。

<a id="known-limits"></a>
## 既知の制限事項

<a id="the-owner-connection-is-a-named-pipe"></a>
### 所有者接続に名前付きパイプを使用

Windows では、所有者接続（owner connection）はホストと同じユーザーアカウントのみが開ける名前付きパイプ（named pipe）であり、呼び出し側も自身のアカウントが所有するパイプにしか接続しません。そのため POSIX と同様、他のローカルユーザーがホストへ到達したりホストになりすましたりすることはできません。どのプロセスがリクエストを送れるかは親プロセスチェーン（ホストが起動したランタイムについてはそのランタイムのプロセスツリー）で判定されます。ただし、同一ユーザー配下の意図的に敵対的なプロセスに対する耐性は POSIX よりも弱くなります。Windows では開く権限を持つ任意のプロセスを親に偽装して子プロセスを生成でき、その子プロセスは親のジョブオブジェクトにも参加できてしまうためです。コマンドが他プロセスを open することをサンドボックスで遮断しているランタイムではこの隙間は塞がれますが、非サンドボックスのランタイムでは塞がれません。

<a id="codex-sandboxed-commands-cannot-reach-the-host"></a>
### Codex：サンドボックス内のコマンドからホストへ到達できない

Codex の Windows サンドボックス内で実行されたコマンドは、Codex の子エージェントからであれ Codex 親ホストのツールからであれ、所有者接続へ到達できません。名前付きパイプが WinError 5 で拒否し、`operation-failed`（`'The mapped Session owner did not acknowledge the operation: [WinError 5] Access is denied.'`）で失敗します。このエラーは呼び出し側のパイプ接続段階で発生するため、ホスト側にはリクエスト自体が届きません。Windows 上の Codex 内では、必ず MCP ツール経由でのみ graftling を使用してください。Codex はツールサンドボックスの外側で MCP サーバーを起動するため、シェルコマンドが失敗する場面でも MCP 経由の子エージェント作成は成功しました。コマンドラインからの `subagents` 呼び出しは macOS と Linux では動作しますが、Codex の Windows サンドボックス内では動作しません。これは Codex 親ホストのツールおよび `[windows] sandbox = "unelevated"` で観測された事象であり、他のサンドボックスモードは未試行です（推測として、パイプのアクセスチェックが Codex の制限付きサンドボックストークンを拒否しています）。

<a id="codex-needs-an-interactive-logon"></a>
### Codex には対話型ログオンが必要

Codex のツールサンドボックスには対話型ログオンセッションが必要です。OpenSSH セッションなどの非対話型ログオン下では、graftling の有無にかかわらず Codex のツールプロセスが初期化中に失敗します（終了コード -1073741502、`0xC0000142`）。一方、対話型コンソールセッションでは同じツールが正常に動作します。Windows Server 2022 上の Codex 0.172.0（`[windows] sandbox = "unelevated"`）で観測された事象であり、他のサンドボックスモード、リモートデスクトップセッション、および他バージョンとの比較は行っていません（推測として、非対話型セッションのウィンドウステーションまたはデスクトップ上で制限付きサンドボックストークンが失敗しています）。

<a id="pi-is-a-host-only"></a>
### Pi はホスト専用

Windows 上の Pi はホストとしてのみ動作し、子エージェントとしては使えません。Pi の子エージェントは Windows 対応がアルファ版の `srt` 内でのみ実行する仕様のため、作成しようとすると `unsupported-runtime` で失敗します。

<a id="claude-code-hosts-only-through-generated-plugin-files"></a>
### Claude Code ホストは生成プラグインファイル経由のみ対応

Windows 上の Claude Code ホストは `configuration --write` 経由でのみ動作し、ネイティブ Windows 版 Claude Code には OS サンドボックスがないため Claude の子エージェントは `unsupported-runtime` で失敗します（graftling は OS サンドボックス内でのみ Claude 子エージェントを実行します）。マーケットプレイスプラグインは Windows ではサポートされていません。Claude Code 2.1.314 では、`PATH` 上の `sh` の有無にかかわらず `sh` ランチャーが動く前にプラグインサーバーが失敗します。セッション開始時、プラグインはこの非対応を通知して `configuration --write` を案内します——トランスクリプト内（プリントモードでは `ui_log` イベント）、`/agents-context`、および `host.log` の行として出力されます（[`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 1.1）。

<a id="a-runtimes-shell-tool-cannot-call-graftling"></a>
### ランタイムのシェルツールからは graftling を呼び出せない

ランタイムのシェルツールから実行したコマンドでは graftling を呼び出せません。ランタイムが直接起動する MCP ツールを使用してください。Pi の bash ツールからの `subagents` 実行は `authority-denied` で失敗しました。Claude Code 配下でも、Bash ツールのスクリプトからプラグインのコンテキスト処理を実行すると「Claude Code 本体ではなくそのセッション配下の子プロセス（PID 付き）から起動された」旨のメッセージで失敗し、そこからの `subagents` も `authority-denied` で失敗しました（Claude Code 2.1.314 および Pi 1.4.0 で確認。DSH のシェルツールは未試行）。なお、同一ユーザーのプロセスが親プロセスを偽装するケースについては、[所有者接続に名前付きパイプを使用](#the-owner-connection-is-a-named-pipe)で述べたとおりです。
