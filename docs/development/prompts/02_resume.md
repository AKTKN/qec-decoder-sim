# Codex prompt — 中断後の再開

The design and development documents are written mostly in Japanese. Read them
as specifications and continue implementation, builds, tests, verification
records, and user-facing updates in English.

このrepositoryのroot/controllerとして、進行中のbenchmark platform v1開発を再開してください。`AGENTS.md`、`STATUS.md`、`docs/development/CONTROLLER.md`、現在phaseの`PHASES.md`/`TEST_MATRIX.md`、最後のverification evidence、Gitの実際のbranch/HEAD/dirty state/remote、Conda環境 `qec-decoder-sim` を照合してください。

稼働中のagent・experiment process・run manifest/checkpointを確認し、前のsessionが終わったという理由だけで同じ処理を二重起動しないでください。完了済みgateを理由なく繰り返さず、不足部分から再開してください。通常のphase commit/pushと必要なdependency forkは引き続き承認済みです。

subagentの所有権と予算を再構成し、残るphaseを自律的に実行してください。最終条件は各物理点10,000 valid shots、48 cases、実データによるrsmfのPDF/PNGとcaption、remote公開確認、`AWAITING_USER_REVIEW`です。すでにこの状態なら図と結果を提示してユーザー確認を待ち、承認を推測しないでください。実際に解消できないblockerがあれば、完了した作業・失敗証拠・最小の必要操作を示してください。
