# Codex prompt 1 — repository と開発環境の準備

現在 VS Code で開いている `qec-decoder-sim` repository について、benchmark platform v1 の自律実装を始めるための **P00 bootstrap** を実施してください。この prompt では P01 の production implementation へ進まず、P00 の環境・文書・検証・commit/push までを完了してください。

まず、既存の適用 instructions、`AGENTS.md`、`STATUS.md`、`.codex-handoff/incoming/` と install report を読み、現在の repo root、branch、HEAD、remote、tracked/untracked changes を確認してください。installer が保全した既存ファイルを上書きせず、新しい文書と現在の instructions/status を意味に沿って統合してください。過去の benchmark/catalog 草案は未検証の入力であり、完成実装ではありません。catalog repository の作成は今回の範囲外です。

必読文書は次です。通常配置が既存ファイルと衝突している場合は incoming 側も読んでください。

- `docs/development/CONTROLLER.md`
- `docs/development/PHASES.md` の P00
- `docs/development/CODEX_SETUP.md`
- `docs/development/ENVIRONMENT.md`
- `docs/development/GIT_WORKFLOW.md`
- `docs/architecture/benchmark_platform_v1_design.md`

あなたを root/controller とし、read-only の repo audit、依存/API確認、review などを利用可能な subagents に委譲してください。親・子・孫の共有予算は初期3、深さは root の下2までです。書込所有権を明示し、Git操作と共有環境へのinstallは親だけが行ってください。現在の IDE/backend が nested/custom agents に対応しなければ flat または serial fallback を記録して続行してください。

`.codex/config.toml` は installer が常に incoming に置いています。既存の project/global config と実際の IDE runtime の対応を確認し、対応する project-local agent 設定だけを統合してください。モデル、provider、trust、sandbox、approval policy は勝手に変更しないでください。CLI の version だけで IDE runtime を判定しないでください。

Conda 環境名は厳密に **`qec-decoder-sim`** とします。`environment.yml` と pinned requirements に従って作成してください。同名環境が存在すれば状態を確認して利用・更新し、削除しないでください。Conda-first/pip-second、親一人のinstall、Relayの固定source/Rust toolchain、実際のnative import/build、rsmfによる小さなPDFとPNGの生成まで検証してください。baseや既存 `.venv` に黙って切り替えないでください。不足するTeX等はuser/environment範囲で解決し、必要な権限が実際に不足する場合だけ具体的なblockerを報告してください。

現在のtest baseline、import元、環境の解決結果、既存failure、docs/設定の検証を記録してください。phase未実装のmoduleやCLIのtestをP00で要求しないでください。gitignore fragmentは既存ルールを維持して統合してください。

この作業の **phaseごとのcommitとpush、内部変更が必要な場合の外部dependency forkは承認済み**です。P00の所有ファイルだけをreview/stageし、専用feature branchへcommit/push、remote SHAを確認してください。無関係なuser changesやraw logsを含めないでください。アクセス制限を無効化せず、実際の認証・承認エラーは原因と最小の必要操作を明記してください。

`STATUS.md` と verification ledger を実測に基づいて更新し、P00 gate と公開確認の成立後に `READY_FOR_IMPLEMENTATION` としてください。最後に、実際の環境・branch・commit/remote・test結果・残る制約と、実装開始promptを新しいCodex chatで実行できるかを報告してください。設計の提案だけで終了せず、実行可能なP00作業を完了してください。
