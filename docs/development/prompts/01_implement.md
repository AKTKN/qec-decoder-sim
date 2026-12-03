# Codex prompt 2 — P01 からユーザー確認までの自律実装

The design and development documents are written mostly in Japanese. Read them
as specifications and work in English throughout implementation, builds, tests,
verification records, and user-facing updates.

このrepositoryの **root/controller agent** として、`qec-decoder-sim` benchmark platform v1 を実装してください。`AGENTS.md`、`STATUS.md`、`docs/development/CONTROLLER.md`、`PHASES.md`、`TEST_MATRIX.md`、`docs/architecture/benchmark_platform_v1_design.md`、`docs/development/SMOKE_AND_FIGURE.md` を読み、実際のrepo・環境・前回evidenceを照合して開始してください。

P00が完了していれば **P01–P08を、各gateが成立するたびに次へ進めてください**。P00に実際の不足があればそれを修復してから進んでください。phaseごとの新promptや再承認は必要ありません。各moduleのmeaningful unit tests、native integration、parallel/storage failure tests、外部packageからのinstalled-wheel利用、legacy regressionを段階ごとに実装・実行してください。必須native testsをskip/mockで合格扱いにしないでください。

subagentsを、仕様/API調査、独立したmodule実装、test、review、docs整備に効果的に使ってください。子から孫へは独立した部分作業だけを委譲し、同時spawned agents初期3・深さ2・書込所有権を親が管理してください。親はtest結果と実diffを確認して統合し、Git操作、dependency fork、共有Conda環境のinstall、phase gate、STATUS更新を担当してください。必要なcapabilityがなければ文書に従いflat/serialへfallbackし、制約を正直に記録してください。

実験・出力の固定要件は次です。

- Stim `surface_code:rotated_memory_z`、`d={5,7,9}`、`rounds=d`、`p={0.0008,0.001,0.002,0.003}`、四つの標準noise引数をすべてp。
- PyMatching / Relay-BP × `xyz` / `z_only` の四条件へ同じphysical samplesを渡す。XYZ PyMatchingはnative correlated decoding。
- 共通出力は `estimated_obs_value` と `correction_weight`。costは各decoderの参照モデルの元のprior LLR和。Relayのiterations/convergedはtyped decoder metadata。
- YAML、shell、public Python APIを提供し、外部decoder解析packageがSinter classを作らず同じAPIを呼べる構成。
- fixed sample identity、automatic task/microbatch sizing、bounded bytes/backpressure、集約Parquet、単一commit coordinator、再開/compaction。手動CPU指定を尊重し、詳細runtime値はautoを既定にする。
- legacy経路を保持し、catalogや他符号の新規対応を今回のcoreへ広げない。

Conda環境は **`qec-decoder-sim`** を使用してください。phaseごとの **commit + push** は承認済みです。親だけがreview済み対象をstage/publishし、remote SHAを確認してください。外部package内部の変更が必要なら公開APIで不十分な証拠を作り、forkで最小修正・native tests・公開commitの確認後、immutable SHAへpinしてください。無関係なlocal changesを巻き込まないでください。

P07で科学的コード・依存・最終configをfreezeし、P08で **各(d,p)につき10,000 valid shots** を実行してください。合計 **120,000 unique physical shots / 480,000 decoder rows / 48 aggregate cases** を機械検査してください。tail paddingとretry重複は分母に含めず、未収束を除外せず、zero-errorを消すためにshotを追加しないでください。

実データから、横軸physical error rate、縦軸effective logical error rate per roundの図を **rsmfを実際に使って** 作成してください。行をPyMatching/Relay-BP、列をxyz/z_onlyとする4panels、それぞれにd=5/7/9の曲線、凡例、95% exact binomial intervals、zero-error upper limits、captionを整えてください。per-round変換は `q=(1-(1-2*k/N)**(1/d))/2` とし、仮定・interval方法をcaptionに記してください。raw countsを保存し、PDFからPNGを作り、数値と体裁の両方をreviewしてください。

結果・図・caption・provenance・再実行command・検証evidenceを整理してcommit/pushした後、`STATUS.md`を **`AWAITING_USER_REVIEW`** にしてください。私が図を確認して明示的にokとするまで`ACCEPTED`にしないでください。最後に実際のPDF/PNG、48件の結果要約、実行revisionと公開revision、test結果、残る制約を提示してください。

中断・context切替時はSTATUSと実プロセス/checkpointを更新・照合し、同じ実験を重複起動せず続行してください。実際のblocker以外で途中終了せず、設計説明のみではなく実装・実験・作図まで進めてください。
