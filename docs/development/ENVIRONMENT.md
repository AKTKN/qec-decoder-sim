# 開発・検証環境

この文書は、実装担当が構築する Conda 環境と検証手順を定義する。環境名は **`qec-decoder-sim`**、Python は 3.12 とする。ここに記載した環境の作成、Relay のビルド、ベンチマーク、作図は、このファイルを追加した時点では実行していない。`requirements/benchmark-baseline.txt` は採用する基準 version set である。

## 1. 環境の作成と所有者

統合担当の親 agent 一人だけが共有 Conda 環境への package installation を行う。他の agent は同じ環境を使用するが、`pip install`、`conda install`、editable install の切り替えを並行実行しない。base 環境を更新せず、`pip install --user` で環境外へ依存関係を混在させない。

以下は、この overlay を適用した repository root で実行する手順である。Conda 自体がなければ、既存の site module またはユーザー領域に導入した Conda-compatible distribution を利用する。同名環境が既に存在する場合は、その prefix と内容を確認する。既存環境を自動削除したり、別名で新しい環境を作って指定名を回避したりしない。

```bash
conda env create --file environment.yml
conda run --no-capture-output -n qec-decoder-sim python --version
MATURIN_PEP517_ARGS=--locked conda run --no-capture-output -n qec-decoder-sim bash -c '
  export PATH="$CONDA_PREFIX/bin:$PATH"
  rustc --version && cargo --version &&
    python -m pip install -r requirements/benchmark-baseline.txt
'
conda run --no-capture-output -n qec-decoder-sim \
  python -m pip install -c requirements/benchmark-baseline.txt -e .
conda run --no-capture-output -n qec-decoder-sim python -m pip check
conda run --no-capture-output -n qec-decoder-sim python scripts/dev/check_native.py
```

Put the Conda binary directory first for the Relay build. An inherited Rustup
path can take precedence even under `conda run`. Maturin's `--locked` option
builds against the `Cargo.lock` shipped at the pinned source revision.

Conda で数値計算・開発用依存関係を導入し、その後に固定した decoder と作図用 package を pip で導入する。最後の editable install は、統合担当が所有する一つの checkout に対してだけ実行する。現行 `pyproject.toml` には `pygltflib` など legacy 用依存関係もあるため、最後の install で解決された追加依存関係も記録する。初期ベンチマークのために `.[full]` 全体を導入する必要はない。pip が既存 Conda package を置き換えた場合は、その差分を環境記録に含める。

`environment.yml` は portable specification であり、OS ごとの解決済み lock ではない。solver failure が起きた場合は、対象 platform と解決不能な制約を記録する。依存関係の pin を無断で外して先へ進めない。

## 2. Relay のビルド条件

採用する Relay commit は `5eb5b8fc61b2169066962ef90e4a6826024b5565`。upstream の `Cargo.toml` は Rust **1.92 以上**を要求し、Python build backend は maturin である。ソースから導入するため、対応する Rust/Cargo と linker が必要になる。`environment.yml` に Rust の制約を含めるが、各 platform での package 解決と実ビルドを通過して初めて利用可能と判定する。Rust の Conda package が対象 platform で解決できなければ、ユーザー領域の固定 toolchain を使用する案を検討し、選択した toolchain と変更理由を記録する。

platform 側で DEM から sparse `H`、observable map、prior vector を構築し、`relay_bp.RelayDecoderF64` に渡す。Relay の `[stim]` extra や Sinter wrapper を使用するためだけに BeliefMatching を追加しない。古い Relay release への置換は、shot ごとの RNG reset を含む挙動が変わるため、自動的なビルド回避策にしない。

一次資料: [Relay Cargo.toml](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/Cargo.toml)、[Python build configuration](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/pyproject.toml)。

## 3. TeX と rsmf の実描画確認

`rsmf==0.2.1` の formatter は Matplotlib の PGF backend と `pdflatex` を設定する。Python package の import 成功や `pdflatex --version` だけでは作図可能と判定しない。PGF/TikZ と実際に利用する LaTeX/font package が使えることを、PDF の生成と PNG への変換で確認する。[rsmf の formatter 実装](https://github.com/johannesjmeyer/rsmf/blob/master/rsmf/abstract_formatter.py)、[Matplotlib PGF documentation](https://matplotlib.org/stable/users/explain/text/pgf.html) を参照する。

TeX は既存の cluster module またはユーザー領域の TeX Live 等を使う。Conda に完全な TeX 環境があると仮定した package 名は指定しない。必要な package を追加するときも、新しい環境またはユーザー領域を対象とする。管理者権限や system library が必要になった場合は、不足する executable/package と失敗ログを具体的に報告する。`sudo` による変更、rsmf の省略、MathText/Agg への黙示的な代替は行わない。`pdftocairo` は system-wide 導入に限定せず、site module または対象環境で利用可能なものを使える。

次の手順を `qec-decoder-sim` 環境で実行する。これは synthetic data による描画検証であり、ベンチマーク結果ではない。

```bash
pdflatex --version
pdftocairo -v
python - <<'PY'
from pathlib import Path
from importlib.metadata import version
import rsmf

out = Path("build/rsmf_preflight")
out.mkdir(parents=True, exist_ok=True)
formatter = rsmf.setup(r"\documentclass[twocolumn,10pt]{revtex4-2}")
fig = formatter.figure(wide=True, aspect_ratio=0.55)
ax = fig.subplots()
ax.plot([0.0008, 0.001, 0.002, 0.003],
        [0.00001, 0.00002, 0.00008, 0.0002],
        marker="o", label=r"$d=5$ (rendering check)")
ax.set(xscale="log", yscale="log", xlabel=r"Physical error probability $p$",
       ylabel=r"Logical error probability per round $q$")
ax.legend()
fig.savefig(out / "rsmf_preflight.pdf", bbox_inches="tight")
print({"rsmf": version("rsmf"), "matplotlib": version("matplotlib")})
PY
pdftocairo -png -singlefile -r 200 \
  build/rsmf_preflight/rsmf_preflight.pdf \
  build/rsmf_preflight/rsmf_preflight
```

生成した PDF と PNG を開き、数式、凡例、軸 label、文字欠けを確認する。実図では同じ formatter 設定を使う。`rsmf.setup` に RevTeX の class string を渡すことと、RevTeX 論文本体をコンパイルすることは別であり、前者だけで `revtex4-2.cls` の存在を必須条件にしない。実際の PGF compile が要求した依存関係を診断する。`formatter.figure` は Figure を一つ返し、`aspect_ratio` は **高さ / 幅**である。

## 4. 複数 worktree でのテスト

各 agent は自分の checkout の `src` を明示し、共有環境に入った別 checkout の package を誤って検証しない。editable install を切り替える代わりに、各 worktree の repository root で以下のように import 元を確認する。

```bash
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python - <<'PY'
from pathlib import Path
import qec_decoder_sim

source_root = (Path.cwd() / "src").resolve()
loaded = Path(qec_decoder_sim.__file__).resolve()
assert loaded.is_relative_to(source_root), (source_root, loaded)
print(loaded)
PY
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim \
  python -m pytest
```

spawn worker や test subprocess も同じ checkout を import することを検証する。`PYTHONPATH` を無視する Python の isolated mode を併用する場合は、subprocess 内で絶対パスの `src` を `sys.path` に追加し、同じ assertion を実施する。import 元の記録と検証した Git revision を test report に残す。

## 5. 再現性の記録

環境構築が成功した時点で、Conda の explicit export と pip の解決結果を別々に保存する。Conda export だけで pip/VCS 依存関係まで再現できるとは扱わない。Python、OS/architecture、Stim、PyMatching、Relay commit、rsmf、Matplotlib、Rust/Cargo、TeX engine、PDF rasterizer、build log を記録する。可能なら利用した wheel の hash と VCS direct URL metadata も保存する。

The P00 `linux-64` resolution is recorded in the [Conda explicit lock](../../requirements/locks/conda-linux-64.explicit.txt)
and the [pip additions](../../requirements/locks/pip-linux-64.txt). On Linux
x86-64, create a fresh `qec-decoder-sim` environment with `conda create --name
qec-decoder-sim --file requirements/locks/conda-linux-64.explicit.txt`. Use
`requirements/locks/pip-linux-64.txt` in place of the baseline requirements in
the locked Relay build command above, then install the checkout. Resolve the
portable specification on other platforms. TeX and the PDF rasterizer are
verified separately with the rendering preflight.

この文書は将来の production CLI が存在するとは仮定しない。実装担当は CLI と shell entry point を作成した後、その実在するコマンドと smoke 結果を [SMOKE_AND_FIGURE.md](SMOKE_AND_FIGURE.md) の受入条件に対応付ける。
