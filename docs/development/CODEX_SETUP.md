# VS Code Codex の設定と実行条件

この handoff は、repository の `AGENTS.md` を作業規約、`docs/development/CONTROLLER.md` を実行手順、`.codex/agents/*.toml` を役割定義として使う。設定は project 内に限定し、選択済み model、provider、sandbox、approval policy、認証情報を変更しない。

仕様の確認日: 2026-12-03。現在の公式ドキュメントは IDE extension での subagent 利用を記載している。インストール済み extension の版、接続先 backend、組織の管理設定までこの handoff が保証するわけではない。開始時に実際の機能を確認し、利用できない場合も同じ設計・受け入れ条件で作業を進める。

## 1. VS Code で開始する

1. 対象 repository の root を VS Code で開く。Codex extension の詳細画面で extension の version を確認する。CLI も使う場合は `codex --version` を別に確認する。CLI の version は、IDE extension に同梱された runtime の version と同一とは限らない。
2. 内容を確認した project に対して、Codex が提示する trust / permissions の UI を使う。project が untrusted の場合、project-local `.codex/` 設定は読み込まれない。repository が自分自身を trusted に変更する処理は追加しない。
3. 既存の `.codex/config.toml`、`.codex/agents/`、`AGENTS.md` がある場合は差分を確認して統合する。既存の global 設定や user instructions を上書きしない。
4. 新しい設定・役割ファイルを配置した後は新しい Codex chat を開始する。認識されない場合は extension を reload して新しい chat で確認する。IDE の既存実行が設定を即時に再読込すると仮定しない。
5. root に次の6文書を読ませ、現在の phase、既存変更、実行権限、利用可能な delegation tools を確認させる。

- `AGENTS.md`
- `STATUS.md`
- `docs/development/CONTROLLER.md`
- `docs/development/PHASES.md`
- `docs/development/TEST_MATRIX.md`
- `docs/architecture/benchmark_platform_v1_design.md`

Codex の設定画面は sidebar の gear から **Codex Settings** を開く。`chatgpt.*` は VS Code の editor settings であり、`.codex/config.toml` のキーではない。`chatgpt.cliExecutable` は公式ドキュメント上、CLI 開発用である。subagent を有効にする目的で bundled executable を手動差し替えしない。[1][2]

## 2. この handoff の project 設定

`.codex/config.toml` は次の設定だけを含む。

```toml
[agents]
enabled = true
max_concurrent_threads_per_session = 3
```

現行の公式設定名は `agents.max_concurrent_threads_per_session` で、primary thread を除いた同時 spawned-agent threads の上限を指定する。`agents.max_threads` は legacy alias である。3は本 handoff の初期並列予算であり、製品の固定上限ではない。root は child と grandchild を合わせてこの予算内で割り当てる。終わった agent が利用枠を解放したかどうかも、実際の runtime 状態から確認する。[3][4]

model と reasoning effort は設定ファイルで固定せず、親の選択を継承する。各 custom agent は `.codex/agents/` 配下の standalone TOML とし、`name`、`description`、`developer_instructions` を定義する。現在の役割は `researcher`、`implementer`、`verifier`、`reviewer`、`documenter` である。[3]

## 3. Nested delegation と fallback

作業規約として許す深さは、root を0として2までとする。

- root は phase、受け入れ条件、共有状態、integration、Git 操作、環境変更を管理する。
- child は root から割り当てられた一つの作業を担当する。
- grandchild は child の独立した部分作業を担当し、さらに delegate しない。

この深さ制限は `AGENTS.md` と role instructions による workflow policy であり、全 backend 共通の hard limit ではない。現在の公式 Codex source の `agents.max_depth` は V1 用で、V2 では無視されると schema に記載されている。そのため、この handoff の既定 config には `max_depth` を入れない。現行 V2 source は親の agent path に子の名前を連結して descendant を構築するが、利用者の IDE runtime で同じ機能が有効かは開始時に確認する。[5][6]

開始時は root が利用可能な tools と読み込まれた roles を確認し、必要なら一つの小さな read-only task で delegation を確認する。nested capability も必要な場合は、予算内で child から read-only grandchild を作れることを確認する。成功していない機能を利用可能と記録しない。

利用できない場合は、次の順で継続する。

1. custom role が認識されない場合は、認識される built-in agent に同じ role instructions と文書参照を task として渡す。
2. grandchild を作れない場合は、その部分作業を root に返し、root が sibling agent に割り当てる。
3. subagent 機能自体がない場合は、root が役割を順次切り替えて serial に実行し、独立 review を実施できなかった場合はその制約を記録する。

fallback によって設計、テスト、受け入れ条件は変えない。feature、sandbox、approval の制限を回避するために別の Codex process を再帰的に起動しない。

## 4. 書き込み所有権と root の専任操作

各 task は、目的、受け入れ条件、ownership ID、明示的な writable-file list、許可された test-output path、delegation budget を持つ。write task はこれらが揃うまで編集しない。不足があれば root に確認し、その間は read-only の準備を進める。

同じ path を複数 agent に同時に割り当てない。child が grandchild にファイルを委譲するときは、自分の所有範囲の一部を明示して、その部分への編集を handback まで停止する。新規ファイルも writable-file list に含める。共有の `STATUS.md`、controller、phase plan は root が更新し、他 agent が編集する場合は一時的に所有権を移す。

commit、push、merge、branch / worktree / remote 操作、dependency fork の作成・公開、package install、環境の作成・変更は root だけが行う。各 phase の検証後の commit と push、および必要な dependency fork は本タスクで承認済みである。ただし実行時のアクセス権・認証・管理ポリシー・承認機構は引き続き適用される。子 agent は必要な変更を root に報告する。

## 5. 権限・trust の扱い

child は親の sandbox と approval 設定を継承する。custom role に `sandbox_mode` や `approval_policy` を書いても、親と別の sandbox を作る方法にはならない。role instructions の「read-only」は行動上の規約であり、独立した OS-level read-only sandbox の保証ではない。[3]

この handoff は `danger-full-access`、`--yolo`、`approval_policy = "never"`、global trust、広い network allowlist を設定しない。既存の管理制約を緩めたり、承認された操作を別経路から再試行して拒否を回避したりしない。必要な正規の承認が発生した場合は、操作、必要性、元の制限を説明する。

標準の `workspace-write` では `.git` や `.codex` などの保護対象がある。通常の source edit が可能でも、commit、設定変更、network を伴う push では別途制約に当たる場合がある。ユーザーによるタスクの承認と、runtime が操作を実行できることを分けて扱う。push が拒否された場合はその事実と local commit を記録し、remote 反映済みとはしない。可能な独立作業は継続する。[7]

## 6. AGENTS.md と長時間作業の context

Codex は global guidance と、project root から現在の directory までの `AGENTS.override.md` / `AGENTS.md` を読み込む。同じ directory では override が優先され、階層ではより深い文書の指示が後に追加される。combined project instructions は既定32 KiBの上限を持つ。`AGENTS.md` を設計書全体の置き場にせず、作業規約と必読文書への参照に限定する。[8]

Markdown 内のリンク先が自動的に全文読み込まれるとは仮定しない。root と各 agent は担当 phase に必要な文書を明示的に読む。新規 chat、resume、context compaction 後は、現在の `STATUS.md` と対象 phase、最後の commit、未完了事項を確認してから継続する。実行ログの全文より、実際に変更した path、検証結果、判断、次の作業を共有状態に残す。

## 公式資料

- [1] [Codex IDE settings](https://learn.chatgpt.com/docs/developer-settings?surface=ide)
- [2] [Config basics / precedence / trusted project](https://learn.chatgpt.com/docs/config-file/config-basic)
- [3] [Subagents / custom agent files / inherited permissions](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- [4] [Configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)
- [5] [OpenAI Codex config schema](https://github.com/openai/codex/blob/main/codex-rs/core/config.schema.json)
- [6] [OpenAI Codex V2 thread spawning](https://github.com/openai/codex/blob/main/codex-rs/core/src/thread_spawn.rs)
- [7] [Agent approvals and security](https://learn.chatgpt.com/docs/agent-approvals-security)
- [8] [Custom instructions with AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
