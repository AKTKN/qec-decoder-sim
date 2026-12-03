# 自律実装 controller

## 1. 制御対象と状態

親 agent は、設計、作業所有権、依存関係、実行結果、公開状態を管理する。工程は [PHASES.md](PHASES.md) の P00–P08。設計の正本は [architecture](../architecture/benchmark_platform_v1_design.md)、実験の最終条件は [SMOKE_AND_FIGURE.md](SMOKE_AND_FIGURE.md)、現在状態は [STATUS.md](../../STATUS.md) に置く。設計書の例示 API は実装対象であり、存在するものとして呼び出さない。

phase の状態は `NOT_STARTED → IN_PROGRESS → VERIFYING → VERIFIED → PUBLISHED` とする。不成立なら `REWORK`、外部要因で進められなければ `BLOCKED` を記録する。テスト成功と remote 公開は別項目で管理する。実装開始用 prompt を受けた後、親は PUBLISHED になった phase の後続へ自律的に進む。フェーズごとの再承認は要求しない。

bootstrap prompt は P00 のみに限定し、終了状態を `READY_FOR_IMPLEMENTATION` にする。実装 prompt は P01–P08 を実行し、最終状態は `AWAITING_USER_REVIEW` とする。実際のユーザー確認より前に `ACCEPTED` としない。

## 2. 開始時の手順

1. repo root、現在の instructions、HEAD、branch、remote、dirty files、既存 `STATUS.md` を確認する。installer の incoming files は差分を読んで統合し、既存の規約・進捗・user edits を維持する。
2. [CODEX_SETUP.md](CODEX_SETUP.md) に従い実際の IDE/runtime と delegation capability を確認する。設定の適用を推測で断定しない。共有 spawned-agent 予算は初期3、孫もその内数とする。
3. [ENVIRONMENT.md](ENVIRONMENT.md) に従い指定 Conda 環境を検証する。依存関係・native build・作図環境を準備し、baseline tests と import 元を記録する。
4. 現在 phase の gate と独立に作業可能な範囲を定め、所有権表を STATUS に作る。未完の既存作業がある場合は新規実装との接続を先に確認する。

環境のインストール、Git 操作、共有文書の編集は親が直列化する。環境変更中の tests は有効な gate として扱わない。複数 agent を動かすためだけに別の Codex process を再帰起動しない。

## 3. 反復手順

以下を最終条件まで繰り返す。

1. **次の作業を確定する。** 現在の gate、失敗 evidence、既存 interface を読み、必要な変更と tests を決める。すでに合格した gate の繰り返しは、変更により影響を受けた場合に限る。
2. **担当を割り当てる。** 研究・実装・検証を、依存関係と書込み先が分離できる範囲で委譲する。共有 interface の変更は親が決定して全担当に伝える。
3. **結果を統合する。** 子の完了報告だけで完了とせず、diff、命令、exit code、import 元、code identity を確認する。差分が衝突した場合は所有権を回収して親が解消する。
4. **review と gate を行う。** 対象 writer を編集終了状態にし、実装担当以外の reviewer に correctness・契約・tests を検査させる。独立 review が利用できない runtime では、親が別の review pass を実施して制約を明記する。実行可能な native tests は省略しない。
5. **evidence を固定する。** 対象 source/tests/config の hash、実際の commands、fail/skip、資源計測、解決した指摘を記録する。以後の変更があれば影響した gate を再実行する。
6. **公開する。** 親が対象だけを stage、review、commit、push し、remote SHA を確認する。STATUS を更新し、次の依存関係が満たされた phase へ進む。

レビュー用 agent と実装 agent が同じ file を同時に修正しない。reviewer は通常 read-only とし、修正提案は実装所有者へ返す。必要なら親が一時的に ownership を移す。

## 4. 委譲 task の最小形式

```text
Task ID / phase:
Role and parent:
Goal:
Read first:
Writable files (including new files):
Allowed test-output directory:
Read-only interfaces / prerequisites:
Required tests and acceptance criteria:
Available child slots / maximum additional depth:
Do not change: environment, Git state, shared contracts without coordination.
Return: changed paths, commands/cwd/import origin, exit codes and test counts,
        code identity, findings resolved/open, limitations, suggested next action.
```

root の並列予算が3の場合、例えば provider 実装、adapter 実装、独立調査に一つずつ割り当てる。adapter child が孫を必要とするなら、その分の空き枠を先に確保する。五つの role 定義があることは五つを同時起動する意味ではない。完了した role は同じ phase の review や別 phase の作業に再利用できる。

task の粒度は、単独で tests と差分を評価できる責務単位にする。単なるファイル数や agent 数を増やすことを目標にしない。P02/provider と P03/native adapters は P01 の契約確定後に並行できる。scheduler、storage、統合を依存 interface 未確定のまま同時実装しない。

## 5. 判断規則

| 観測された状況 | 親の動作 |
| --- | --- |
| gate と review が合格 | commit・push・remote確認後に次 phase |
| 実装/test failure | 原因を特定し、所有者へ bounded fix task、関連 gate を再実行 |
| 必須 native test が skip | 未合格。依存/build/API不足を修正する |
| 既存 legacy failure | baseline と新規 regression を区別し、移行に影響するものを修正。無関係な既存不具合は根拠と範囲を記録 |
| 公開 API では要件を満たせない外部 dependency | 最小 reproducer を作り、必要な場合だけ fork、native tests、immutable commit pin |
| push/auth または管理された approval が拒否 | local work と証拠を保全。公開を完了扱いにせず、拒否理由と必要な対応を明示 |
| 性能/メモリが不足 | task/microbatch/active permits/storage を調整。iteration budgetやshot数を下げない |
| テストした source が後から変わった | 影響する tests と review を更新。既存の成功を新 source に流用しない |
| P08中に科学的コード修正が必要 | 該当 phase へ戻り、新 revision・新 run identity で必要な実験を再実行 |
| 図の体裁だけの修正 | 同じ保存済み counts から再描画し、データと対応を確認 |

blocking が解消できない場合も独立して安全に行える作業を終え、STATUS に最小再開手順を残す。承認済み操作に毎回確認を求めない一方、現在の権限やアクセス制限を無効化しない。

## 6. 長時間実行と再開

主要な進展、方針変更、失敗、phase 公開時に簡潔な進捗を知らせる。長い tool 呼出しや実験では利用可能な poll/log 機構を使い、実際の進捗と最後に durable commit された範囲を区別する。実験プロセスの PID、run directory、開始 revision、checkpoint を記録し、context が切り替わっただけで同じ run を二重起動しない。

context compaction または新しい chat では STATUS と最後の evidence を読み、実プロセス・Git・manifest を照合して継続する。client 終了、PC sleep、サービスの利用制限をこの文書で解消できるとは扱わない。中断した場合は `02_resume.md` だけで継続できる状態を残す。

最後に未終了の agent/task/process を確認し、不要な作業を止める。P08 の図と counts、run identity、実際の commands、commit/remote をユーザーに提示し、`AWAITING_USER_REVIEW` で制御を返す。
