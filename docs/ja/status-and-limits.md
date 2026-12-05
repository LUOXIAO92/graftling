# 対応状況と制限事項

実機のランタイムで実行確認済みの範囲、自動テストでのみカバーされている範囲、およびプラットフォーム横断で適用される制限事項をまとめています。Windows 固有の状況については [Windows](windows.md) を、全体の概要については [README](../../README.ja.md) を参照してください。

<a id="what-works-today"></a>
## 現在の動作確認状況

**実機（Real）** は、実際のランタイムを動かした実機ホスト上で観測された動作を意味します。**テストのみ（Tests）** は、スタブ（模擬ランタイム）を用いた自動テストのみで検証された動作を意味し、実機ホストでは未試行として扱ってください。「ランタイム × ランタイム」の全組み合わせを実機ホストで走らせる検証はまだ完了しておらず、**テストのみ**と記された項目は動作するよう実装されているものの、実機実行ではまだ観測されていません。

| 機能 | Claude Code ホスト | Codex ホスト | Pi ホスト | DSH ホスト |
| --- | --- | --- | --- | --- |
| ホストとしてのアタッチ | 対応（`configuration --write` 経由。`/agents-context` で紐づけを表示）。実機確認済み。`graftling` マーケットプレイスプラグイン：プロジェクトスコープの `claude -p`（`create`、`wait`）で実機確認済み、対話利用は未試行 | 対応（1 回の実行につき 1 つの指示を実行するヘッドレス親。`--resume` で継続）。実機確認済み | 対応（Pi 拡張機能として動作）。`-e` は実機確認済み、`pi install` は未試行 | 対応（DSH プラグインとして動作）。`--patch` は実機確認済み、`dsh plugin add` は未試行 |
| `create`, `status`, `wait`, `send`, `interrupt`, `resume`, `retire` | 対応。実機：`create`、`wait`、`send`、`resume`。テストのみ：`interrupt`、`retire` | 対応。実機：`create`、`wait`、`status`、`send`、`resume`。テストのみ：`interrupt`、`retire` | 対応。実機：`create`、`status`、`wait`、`resume`。テストのみ：`send`、`interrupt`、`retire` | 対応。実機：`create`、`wait`、`send`、`resume`。テストのみ：`interrupt`、`retire` |
| 子ランタイムの選択 | `claude` は常時利用可。`codex`・`dsh`・`pi` には `runtimes` エントリが必要（なければ `unsupported-runtime`） | `codex` は常時利用可。`claude`・`dsh`・`pi` には `runtimes` エントリが必要（なければ `unsupported-runtime`） | `pi` と `claude` は常時利用可、`dsh` はモデル設定があれば可。`codex` には `codex` セクションが必要（なければ `invalid-config`） | `dsh` と `claude` は常時利用可。`codex` には `codex` セクションが必要（なければ `invalid-config`）、`pi` には `pi` セクションが必要（なければ `unsupported-runtime`） |
| 子ごとのモデル・推論強度の選択 | 対応。Codex 子エージェントで実機確認済み：デフォルトと一致するモデル指定、および `low` 推論強度での上書き | 対応。実機：Claude 子のモデルと推論強度、DSH 子の推論強度 | 対応。実機：Claude 子のモデル。テストのみ：推論強度 | 対応。実機：Claude 子のモデル。テストのみ：推論強度 |
| 親への通知（各 1 回） | Main Session へプッシュ、または次の結果に `main_notices` として添付。実機：次回結果への添付。テストのみ：プッシュ | 親のターン中にホストイベントとして配信（保留分は `--resume` で配信）。実機確認済み | Pi Session 内のメッセージとして配信し、アイドル時はターンを開始。実機：実行中の親への配信。テストのみ：アイドル時の親および再開後の配信 | DSH のリレー経由でメッセージとして配信。実機：実行中の Session への配信。テストのみ：保留と再開時の配信 |
| 承認リクエストのリレー | リクエストごとに通知 1 件を送って `wait` を早期終了し、`requests` と `reply` で応答。テストのみ | 同じ仕組み（このホスト下ではテストのみ。Python インターフェース経由では実機 Codex 子の拒否がテスト親へ到達することを確認済み）。`auto_review` 下では Codex が先に判定し、拒否または失敗のみが親へ届く | 同じ仕組み。実機：Claude 子のリクエストを 1 回確認（親が先に応答した後に通知が届く場合あり） | 同じ仕組み。テストのみ |
| レビュープラグイン | 接続の `review` 設定を通じて 4 ランタイムすべての子に対応。各アダプター単体は Python インターフェース経由でテスト親に対し実機確認済み、このホスト下ではテストのみ | Claude Code ホストと同様 | Claude Code ホストと同様 | Claude Code ホストと同様 |
| アーカイブ | 対応（`save_normalized_sessions` 有効時）。テストのみ | 対応。実機：Codex 子エージェント | 対応。テストのみ | 対応。テストのみ |
| 他ランタイム上の子エージェント | 実機：Codex。テストのみ：DSH、Pi | 実機：Claude、DSH。テストのみ：Pi | 実機：Claude。テストのみ：Codex、DSH | 実機：Claude。テストのみ：Codex、Pi |
| 孫エージェントからの通知 | どのランタイムでも孫の親にあたる子エージェントへ各 1 回配信し、その子が停止中は保留。テストのみ | Claude Code ホストと同様 | Claude Code ホストと同様 | Claude Code ホストと同様 |
| ホスト終了時の停止処理 | このプロセスが実行するすべての子を（合計最大 10 秒で）停止し、結果を次回起動まで保持。実機：確認済み停止。テストのみ：未確認停止（`host.log` の `stop-unconfirmed`）、および強制終了されたホストの DSH 子プロセスグループをウォッチャーが停止して `host.log` に記録する動作 | 同じ動作（stderr と `--output` の `stop_unconfirmed` に報告）。実機：確認済み停止。テストのみ：未確認停止 | 同じ動作（stderr に報告し、拡張機能のシャットダウンハンドラーが reject）。テストのみ | 同じ動作（stderr と DSH ロガーに報告）。テストのみ |

上の表には、Claude と Pi の子エージェントが拒否される Windows 環境は含まれていません。[Windows](windows.md) を参照してください。

**Google Antigravity ホスト：自動テストおよび macOS 上の実機 `agy` CLI セッションで確認。** 実機の `agy` セッションでは、プラグインのファイル構成、ツール名、サーバーを起動したプロセス配下でのフック実行、ツール呼び出し、Claude の子エージェント、通知の配信、およびネイティブサブエージェントの拒否を確認しました。スタブプロセスを用いた自動テストでは、プラグインファイルの生成、フック経由の呼び出し紐づけ、各種拒否（フック未到達、Antigravity 外やモデルのツール呼び出しからのフック実行、Antigravity サブエージェント、管理対象の子によるホスト起動、2 重ホスト起動）、`main_notices` と呼び出しキャンセル時の通知返却、スタブ `agentapi` を用いたアイドル会話への通知プッシュ（マージ、`wait` 優先、別会話や停止中の非プッシュ、あらゆる失敗時の `main_notices` フォールバック）、実機 `agy` と同様に `ANTIGRAVITY_*` も `agentapi` もない状態で起動したホストがスタブ管理対象 Sidecar または 0600 FIFO ハンドシェイク経由の `register-agentapi` から `agentapi` を受け取って待機中の通知をプッシュする動作、ハンドシェイクの拒否条件、一時設定ディレクトリでの Sidecar のインストールと削除、CSRF トークンが通常ファイルに一切残らないこと、`ANTIGRAVITY_*` が子に決して渡らないこと、および graftling を import できない環境で標準ライブラリのみの登録スクリプトが登録を行うことを検証しています。さらに macOS 上の実機対話型 `agy` CLI セッションでは、`SessionStart` / `PreInvocation` の案内表示、標準サンドボックス内での `register_agentapi.py` による 0600 FIFO ハンドシェイク、およびアイドル会話のウェイクアップ（`agy agentapi send-message`）を一気通貫で実行し、通常ファイルに CSRF トークンが残らないことを確認しました（管理対象 Sidecar のファイル出力は `agy` を起動せず一時設定ディレクトリで確認）。2.0 デスクトップアプリと IDE は CLI と同じプラグイン仕様を共有しますが、実機では未試行です（[Antigravity](install/antigravity.md)）。

**Google Antigravity 子エージェント（`agy acp`）：自動テスト／スタブ検証のみ。** スタンドアロンのプロトコル調査に対して実機の `agy acp`（1.5.20、macOS）が返した応答に合わせて作られたスタブを用い、`create`、`models`、複数ターン、`session/load` 経由の `send` と `resume`、子専用の MCP チャネルとカーネル PID チェック、親またはレビュアーによる権限リクエスト応答、`interrupt`、`retire`、および Session v5 アーカイブを自動テストで検証しています。どのホストからも、graftling 管理下の Antigravity 子エージェントを実機の `agy acp` 上で動かした実績はまだありません（[子エージェントとしての Antigravity](install/antigravity.md#antigravity-as-a-child-agy-acp)）。

Pi の子エージェントは、まだ実機の親ホスト配下では実行されていません。実機の Pi 子エージェントは Python インターフェース経由のテスト親のもとでのみ実行されており、実機 Pi 子エージェントからの `ask_parent` は一度も実行されていません。

実機確認では、それぞれ当時の graftling ビルドに対して DSH `0.2.2-alpha.2`、Pi `1.4.0`、`codex-cli` 0.164.0、および Claude Code 2.1.312 / 2.1.314 を使用しました。現行バージョン全体を通しで走らせる実機検証はまだ行われていません（特に停止処理のコードは、実機でのシャットダウン検証後にあたる 0.2.2 および 0.2.4 で変更されています）。

<a id="known-limits"></a>
## 既知の制限事項

- Antigravity の子エージェントはユーザー自身の agy ログインで動く公式 `agy acp` であり、現時点ではスタブテストのみで検証されています。`agy` は子自身の `subagents` 呼び出しを含むすべてのシェルコマンドおよび MCP ツール呼び出しの前に親（またはレビュアー）へ確認を求めます（[子エージェントとしての Antigravity](install/antigravity.md#antigravity-as-a-child-agy-acp)）。
- Antigravity ホストが処理するのは、その `agy` セッションにおける最初の会話のみです。`agy` はネイティブサブエージェント（`invoke_subagent`）に対しても同一プロセス内で親マーカーなしにトップレベル会話と同じフック入力を渡すため、同じ `agy` プロセス内の他のすべての会話（ネイティブサブエージェントやユーザー自身が新しく開いた会話を含む）は `PreToolUse` で拒否されます。別の会話を始めるには `agy` を終了し、プロジェクトフォルダ内で再起動してください。ホストは、ユーザープロンプトを伴う `SessionStart` または `PreToolUse` が最初に届いた会話にバインドします（`agy` はホスト待受開始前に `SessionStart` を発火させることがあり、またサブエージェントのフックにはプロンプトが含まれないためです）。モデルのツール呼び出しから直接フックコマンドが実行された場合、ホスト側で呼び出し元の環境変数を検査して拒否できるのは macOS と Linux（Apple プラットフォームバイナリを除く）に限られ、それ以外の環境ではフックコマンド自身の自己拒否のみとなるため、事前に環境変数からマーカーを消去したツール呼び出しは検知できません（[呼び出しの検証方法](install/antigravity.md#how-a-call-is-verified)）。
- Antigravity ホストが `agentapi send-message` でアイドル会話へ通知をプッシュできるのは、`agentapi` を取得した後のみです。実機の `agy` は `agentapi` なしでサーバーを起動するため、管理対象 Sidecar または会話内での 1 回の `register-agentapi` 実行から受け取ります（Sidecar 本体の実機セッション稼働はまだ未確認であり、Sidecar ファイルのフィールドや会話への依頼フック出力は Antigravity の公開ドキュメントではなく仕様に基づいています）。取得前やプッシュ失敗時には、通知は `wait`、`status`、または次の `subagents` 結果で届きます（[通知](install/antigravity.md#notices)）。
- ホストは Sidecar または会話内のコマンドから受け取った `agentapi` をサンドボックス外で実行します。プロジェクト内・データルート内・一時ディレクトリ内の実行ファイル、グループや他者が書き込み可能なファイル、およびホスト自身が起動したプロセスからの引き渡しは拒否しますが、同一 Antigravity プロセス内の任意の会話のモデルコマンドは会話 ID を省くことで登録でき、また同一ユーザーの非サンドボックスプロセスはリクエスト通過中にハンドシェイクの 0600 FIFO を読み取ることが可能です。ホスト生存中に古くなった値を Sidecar が差し替えることはありませんが、`register-agentapi` を実行すれば更新されます。データルートがワークスペースおよび `/tmp` の外にある場合、サンドボックスがハンドシェイクを拒否することがあります（[ハンドシェイクの制限事項](install/antigravity.md#limits-of-the-handshake)）。
- `create` の `workspace` は子エージェントの作業ディレクトリを呼び出し元のディレクトリ配下へ絞り込むだけであり、単独のサンドボックスではありません。隔離されるかどうかは、各ランタイム自身のサンドボックスが作業ディレクトリに従うかに依存します（[`PUBLIC_API.md`](../../PUBLIC_API.md) セクション 2）。
- ネイティブ Session にランタイム間の互換性はありません。子エージェントは起動したランタイム上でのみ継続できます。
- 環境変数のフィルタリングは子エージェントの環境を自身の認証情報のみに絞りますが、モデルがディスク上の到達可能なファイルを読み取ることまでは防げません（[子エージェントの環境変数に渡される内容](configuration.md#what-a-childs-environment-holds)）。
- ホスト固有の制限事項は各ガイドの末尾に記載しています：[Claude Code](install/claude-code.md#limits)、[Codex](install/codex.md#limits)、[Pi](install/pi.md#limits)、[DSH](install/dsh.md#limits)。
- Windows 固有の制限事項は [Windows](windows.md#known-limits) を参照してください。
