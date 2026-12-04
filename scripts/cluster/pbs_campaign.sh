#!/bin/sh
set -eu
umask 077

scripts=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
launcher="$scripts/pbs_campaign.sh"
new_line='
'

fail() { printf '%s\n' "$*" >&2; exit 1; }

positive() {
    case $1 in ''|0|0*|*[!0-9]*) fail "$2 must be a positive integer" ;; esac
}

absolute() {
    case $1 in /*) ;; *) fail "$2 must be an absolute path" ;; esac
}

load_site() {
    . "$1"
    : "${QEC_PYTHON:=}" "${QEC_CONDA:=}" "${QEC_CONDA_ENV:=}" "${QEC_WHEEL_DIR:=}"
    : "${QEC_PREP_CPUS:=2}" "${QEC_PREP_MEMORY:=4gb}" "${QEC_PREP_WALLTIME:=00:30:00}"
    : "${QEC_PREP_QUEUE:=}"
    if [ -n "$QEC_PYTHON" ]; then
        absolute "$QEC_PYTHON" QEC_PYTHON
        [ -z "$QEC_CONDA$QEC_CONDA_ENV" ] || fail 'Select one site interpreter'
    else
        absolute "$QEC_CONDA" QEC_CONDA
        printf '%s\n' "$QEC_CONDA_ENV" | grep -Exq '[A-Za-z0-9_][A-Za-z0-9_.@-]*' ||
            fail 'Set QEC_CONDA_ENV to a Conda environment name'
    fi
    positive "$QEC_PREP_CPUS" QEC_PREP_CPUS
    printf '%s\n' "$QEC_PREP_MEMORY" | grep -Eixq '[1-9][0-9]*(kb|mb|gb|tb)' || fail 'Invalid QEC_PREP_MEMORY'
    printf '%s\n' "$QEC_PREP_WALLTIME" | grep -Exq '[0-9]+:[0-5][0-9]:[0-5][0-9]' || fail 'Invalid QEC_PREP_WALLTIME'
    if [ -n "$QEC_PREP_QUEUE" ]; then
        printf '%s\n' "$QEC_PREP_QUEUE" | grep -Exq '[A-Za-z0-9_][A-Za-z0-9_.@-]*' || fail 'Invalid QEC_PREP_QUEUE'
    fi
}

python_cmd() {
    if [ -n "$QEC_PYTHON" ]; then
        "$QEC_PYTHON" -I "$@"
    else
        "$QEC_CONDA" run --no-capture-output -n "$QEC_CONDA_ENV" python -I "$@"
    fi
}

benchmark() { python_cmd -m qec_decoder_sim.benchmark "$@"; }

bind_file() {
    if ! ln -- "$1" "$2" 2>/dev/null; then
        cmp -s -- "$1" "$2" || fail "Request or staged file changed: $2"
    fi
}

verify_hashes() {
    sha256sum --check --strict --quiet "$1" || fail "Staged inputs changed: $1"
}

queue_once() (
    claim=$1
    request=$2
    shift 2
    if ! mkdir -- "$claim" 2>/dev/null; then
        [ "$(cat -- "$claim/request.sha256" 2>/dev/null)" = "$request" ] ||
            fail "Existing claim has a different or incomplete request: $claim"
        [ -s "$claim/job_id" ] || fail "Inspect scheduler state before another attempt: $claim"
        cat -- "$claim/job_id"
        exit
    fi
    printf '%s\n' "$request" >"$claim/request.sha256"
    printf '%s\n' "$@" >"$claim/qsub.argv"
    if ! timeout 30 "$@" >"$claim/qsub.out" 2>"$claim/qsub.err"; then
        fail "Submission unresolved. Inspect scheduler state and $claim/qsub.err"
    fi
    job=$(cat -- "$claim/qsub.out")
    case $job in *"$new_line"*) fail "Unexpected qsub output in $claim" ;; esac
    printf '%s\n' "$job" | grep -Exq '[0-9]+(\.[A-Za-z0-9_.-]+)?' || fail "Unexpected qsub output in $claim"
    printf '%s\n' "$job" >"$claim/job_id.tmp"
    mv -- "$claim/job_id.tmp" "$claim/job_id"
    printf '%s\n' "$job"
)

setup_environment() (
    requirements=$1
    replace=$2
    cd -- "$(dirname -- "$requirements")"
    if [ -n "$QEC_PYTHON" ] && [ ! -x "$QEC_PYTHON" ]; then
        absolute "${QEC_BOOTSTRAP_PYTHON:-}" QEC_BOOTSTRAP_PYTHON
        case $QEC_PYTHON in */bin/python) ;; *) fail 'New venv interpreter must end in /bin/python' ;; esac
        "$QEC_BOOTSTRAP_PYTHON" -I -m venv "${QEC_PYTHON%/bin/python}"
    fi
    set -- --disable-pip-version-check install
    if [ -n "$QEC_WHEEL_DIR" ]; then
        absolute "$QEC_WHEEL_DIR" QEC_WHEEL_DIR
        set -- "$@" --no-index --only-binary=:all: --find-links "$QEC_WHEEL_DIR"
    fi
    [ "$replace" = no ] || set -- "$@" --no-deps --force-reinstall
    python_cmd -m pip "$@" -r "$requirements"
    python_cmd -m pip check
)

prepare_campaign() (
    campaign=$1 runtime=$2 work=$3 attempt=$4 offline=$5 cap=$6 inputs=$7
    exec 9>"$work/prepare.guard"
    flock -n 9 || fail "Preparation already holds the work directory: $work"
    jobs="$work/jobs/attempt-$attempt"
    test ! -e "$jobs/ready.sha256" || fail "This attempt is already prepared: $jobs"
    mkdir -p -- "$jobs" "$work/prepared"
    lock="$work/prepared/benchmark.lock.json"
    sha256sum -- "$campaign" >"$jobs/campaign.sha256"
    bind_file "$jobs/campaign.sha256" "$work/prepared/campaign.sha256"
    if [ ! -f "$lock" ]; then
        set -- prepare "$campaign" --output "$lock"
        [ "$offline" = no ] || set -- "$@" --offline
        benchmark "$@"
    fi
    benchmark preflight --lock "$lock" --runtime "$runtime" >"$jobs/preflight.json"
    set -- submit --lock "$lock" --runtime "$runtime" --output "$jobs" --attempt "$attempt" --dry-run
    [ -z "$cap" ] || set -- "$@" --max-shots "$cap"
    benchmark "$@"
    python_cmd "$scripts/pbs_plan.py" "$jobs/job-plan.json" "$inputs" "$lock" "$runtime"
    verify_hashes "$jobs/ready.sha256"
    printf '%s\n' "$jobs/ready.sha256"
)

compute() {
    [ -n "${PBS_JOBID:-}" ] || fail 'Start the job through the login-node launcher'
    stage=$1 site=$2 input=$3 runtime=$4 work=$5 attempt=$6 offline=$7 cap=$8 replace=$9
    shift 9
    inputs=$1
    verify_hashes "$inputs"
    load_site "$site"
    unset PYTHONPATH
    export PYTHONNOUSERSITE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
    export NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 RAYON_NUM_THREADS=1
    case $stage in
        setup) setup_environment "$input" "$replace" ;;
        prepare) prepare_campaign "$input" "$runtime" "$work" "$attempt" "$offline" "$cap" "$inputs" ;;
        verify)
            dataset=$(python_cmd "$scripts/pbs_plan.py" --dataset "$runtime")
            benchmark verify "$dataset"
            benchmark summarize "$dataset" ;;
        *) fail "Unknown compute action: $stage" ;;
    esac
}

stage_job() (
    stage=$1 site=$2 input=$3 runtime=$4 work=$5 attempt=$6 offline=$7 cap=$8 replace=$9
    stage_dir="$work/$stage/attempt-$attempt"
    mkdir -p -- "$stage_dir"
    temporary=$(mktemp -d "$stage_dir/.stage.XXXXXXXX")
    set -- "$site" "$launcher" "$scripts/pbs_plan.py"
    [ -z "$input" ] || set -- "$@" "$input"
    [ -z "$runtime" ] || set -- "$@" "$runtime"
    sha256sum -- "$@" >"$temporary/inputs.sha256"
    bind_file "$temporary/inputs.sha256" "$stage_dir/inputs.sha256"
    {
        printf '#!/bin/sh\nexec sh'
        for value in "$launcher" _compute "$stage" "$site" "$input" "$runtime" "$work" \
            "$attempt" "$offline" "$cap" "$replace" "$stage_dir/inputs.sha256"; do
            case $value in *"$new_line"*) fail 'PBS arguments must fit on one line' ;; esac
            printf " '%s'" "$(printf '%s' "$value" | sed "s/'/'\\\\''/g")"
        done
        printf '\n'
    } >"$temporary/job.pbs"
    bind_file "$temporary/job.pbs" "$stage_dir/job.pbs"
    unlink "$temporary/inputs.sha256"
    unlink "$temporary/job.pbs"
    rmdir -- "$temporary"
    set -- qsub -N "qec-$stage" -l "select=1:ncpus=$QEC_PREP_CPUS:mem=$QEC_PREP_MEMORY" \
        -l "walltime=$QEC_PREP_WALLTIME" -o "$stage_dir/scheduler.out" -e "$stage_dir/scheduler.err"
    [ -z "$QEC_PREP_QUEUE" ] || set -- "$@" -q "$QEC_PREP_QUEUE"
    set -- "$@" "$stage_dir/job.pbs"
    request=$({ sha256sum -- "$stage_dir/job.pbs" "$stage_dir/inputs.sha256"; printf '%s\n' "$@"; } | sha256sum)
    queue_once "$stage_dir/submission" "$request" "$@"
)

submit_plan() (
    jobs="$1/jobs/attempt-$2"
    verify_hashes "$jobs/ready.sha256"
    mkdir -p -- "$jobs/submissions"
    request=$(sha256sum -- "$jobs/ready.sha256")
    while IFS= read -r shard; do
        [ "${#shard}" -eq 64 ] || fail 'Invalid prepared point ID'
        case $shard in *[!0-9a-f]*) fail 'Invalid prepared point ID' ;; esac
        set --
        while IFS= read -r arg; do set -- "$@" "$arg"; done <"$jobs/$shard.argv"
        [ "${1:-}" = qsub ] || fail 'Invalid prepared qsub argv'
        job=$(queue_once "$jobs/submissions/$shard" "$request" "$@")
        printf '%s\t%s\n' "$shard" "$job"
    done <"$jobs/shards.txt"
)

usage() {
    fail 'Usage:
  pbs_campaign.sh setup SITE REQUIREMENTS WORK [--attempt N] [--replace]
  pbs_campaign.sh prepare SITE CAMPAIGN RUNTIME WORK [--offline] [--attempt N] [--max-shots N]
  pbs_campaign.sh submit WORK [--attempt N]
  pbs_campaign.sh verify SITE RUNTIME WORK [--attempt N]'
}

stage=${1:-}
[ "$#" -gt 0 ] || usage
shift
if [ "$stage" = _compute ]; then compute "$@"; exit; fi
[ -z "${PBS_JOBID:-}" ] || fail 'Submit jobs from the login node'
input= runtime=
case $stage in
    setup) [ "$#" -ge 3 ] || usage; site=$1 input=$2 work=$3; shift 3 ;;
    prepare) [ "$#" -ge 4 ] || usage; site=$1 input=$2 runtime=$3 work=$4; shift 4 ;;
    verify) [ "$#" -ge 3 ] || usage; site=$1 runtime=$2 work=$3; shift 3 ;;
    submit) [ "$#" -ge 1 ] || usage; work=$1; shift ;;
    *) usage ;;
esac
attempt=1 offline=no cap= replace=no
while [ "$#" -gt 0 ]; do
    case $1 in
        --attempt) [ "$#" -ge 2 ] || usage; attempt=$2; shift 2 ;;
        --offline) [ "$stage" = prepare ] || usage; offline=yes; shift ;;
        --max-shots)
            [ "$stage" = prepare ] && [ "$#" -ge 2 ] || usage
            positive "$2" --max-shots
            cap=$2
            shift 2 ;;
        --replace) [ "$stage" = setup ] || usage; replace=yes; shift ;;
        *) usage ;;
    esac
done
positive "$attempt" --attempt
if [ "$stage" = submit ]; then submit_plan "$(realpath -e -- "$work")" "$attempt"; exit; fi
site=$(realpath -e -- "$site")
[ -z "$input" ] || input=$(realpath -e -- "$input")
[ -z "$runtime" ] || runtime=$(realpath -e -- "$runtime")
work=$(realpath -m -- "$work")
load_site "$site"
stage_job "$stage" "$site" "$input" "$runtime" "$work" "$attempt" "$offline" "$cap" "$replace"
