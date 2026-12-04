"""Local synchronous process boundary for the published Tesseract extension."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import math
import os
import re
import signal
import struct
import subprocess
import sys
from importlib import metadata
from importlib.machinery import EXTENSION_SUFFIXES
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from pathlib import Path
from weakref import finalize

_DISTRIBUTION = "tesseract-decoder"
NATIVE_MODULE = "tesseract_decoder"
_AUDITED_VERSION = "0.1.1.dev20261117025421"
_AUDITED_BINARY = "d42af277429ae1a8e3c530ba5141f78186ceb2bee68c7d87fc54c313d771cc38"
_AUDITED_SOURCE = "e93559ae8cd6d1679acc9812805ab4f8ed564a9b"
_AUDITED_WHEEL = "24764b36bfbd7b5cacf9ea3f601d4141b8bfe6cfd928b83d84964c834e0149e0"
_MAX_NATIVE_INDEX = (1 << 31) - 1
_GENERATION_KEYS = frozenset(("num_det_orders", "det_order_method", "seed"))
_CONFIG_INPUTS = _GENERATION_KEYS | {"dem", "det_orders"}
_WEIGHT_DOMAIN = "tesseract_retained_error"
_WEIGHT_SOURCE = "tesseract_retained_dem"
# The official Linux wheel maps about 242 MiB at import with one BLAS thread.
# Reserve extra address space for Python, Stim and sparse-matrix validation.
PROCESS_BYTES = 384 * 1024**2
_THREAD_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "BLIS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "RAYON_NUM_THREADS",
)


def distribution() -> metadata.Distribution:
    if sys.platform != "linux" or struct.calcsize("P") != 8:
        raise ImportError("The upstream Tesseract process adapter requires 64-bit Linux")
    try:
        installed = metadata.distribution(_DISTRIBUTION)
    except metadata.PackageNotFoundError as error:
        raise ImportError("Install a compatible public tesseract-decoder wheel with pip") from error
    if installed.version == f"{_AUDITED_VERSION}+qec.1":
        raise ImportError(
            f"The upstream Tesseract adapter requires a public release, found {installed.version}"
        )
    return installed


def _extension():
    installed = distribution()
    try:
        from tesseract_decoder import tesseract

        origin = Path(tesseract.__file__).resolve(strict=True)
        if not origin.name.endswith(tuple(EXTENSION_SUFFIXES)):
            raise ValueError("the consumed Tesseract module is not a native extension")
        record = next(item for item in installed.files or () if item.locate().resolve() == origin)
        if record.hash is None or record.hash.mode != "sha256":
            raise ValueError("the native extension has no installed SHA-256 RECORD entry")
        digest = hashlib.sha256()
        with origin.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024**2), b""):
                digest.update(chunk)
        actual = base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode()
        if actual != record.hash.value:
            raise ValueError("the native extension differs from its installed distribution")
        if not callable(tesseract.TesseractConfig):
            raise TypeError("TesseractConfig is unavailable")
        direct = json.loads(installed.read_text("direct_url.json") or "{}")
        fingerprint = digest.hexdigest()
        source_commit = direct.get("vcs_info", {}).get("commit_id")
        archive_sha256 = direct.get("archive_info", {}).get("hashes", {}).get("sha256")
        if installed.version == _AUDITED_VERSION and fingerprint == _AUDITED_BINARY:
            source_commit = _AUDITED_SOURCE
            archive_sha256 = _AUDITED_WHEEL
        implementation = {
            "distribution": _DISTRIBUTION,
            "version": installed.version,
            "native_module": NATIVE_MODULE,
            "binary_sha256": fingerprint,
            "project_url": installed.metadata.get("Home-page"),
            "source_commit": source_commit,
            "source_archive_sha256": archive_sha256,
        }
    except (AttributeError, ImportError, OSError, StopIteration, TypeError, ValueError) as error:
        raise ImportError(
            f"Cannot load or verify the public Tesseract extension: {error}"
        ) from error
    return tesseract, str(origin), implementation


def _enum(value, enum_type):
    members = getattr(enum_type, "__members__", {})
    if not isinstance(value, str) or value not in members:
        raise ValueError(
            f"Unsupported Tesseract enum value {value!r}; available: {', '.join(members)}"
        )
    return members[value]


def _parameter_value(value, api):
    if isinstance(value, (list, tuple)):
        return [_parameter_value(item, api) for item in value]
    if isinstance(value, str) and value.startswith(f"{NATIVE_MODULE}."):
        # Fully qualified enum members make future options unambiguous without
        # guessing whether their ordinary strings are meant to be enums.
        *path, name = value.split(".")[1:]
        enum_type = api
        for field in path:
            enum_type = getattr(enum_type, field, None) if field.isidentifier() else None
        return _enum(name, enum_type)
    if value is None or type(value) in (bool, int, float, str):
        return value
    raise TypeError("Tesseract configuration values must be scalars or lists")


def _public_value(value):
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if isinstance(value, (list, tuple)):
        return [_public_value(item) for item in value]
    name = getattr(value, "name", None)
    if isinstance(name, str) and name in getattr(type(value), "__members__", {}):
        return name
    raise TypeError("Native configuration value has no auditable scalar/list/enum representation")


def _verify_orders(orders, width):
    if not isinstance(orders, (list, tuple)):
        raise TypeError("det_orders must be a sequence of detector permutations")
    for order in orders:
        if (
            not isinstance(order, (list, tuple))
            or len(order) != width
            or any(type(index) is not int or not 0 <= index < width for index in order)
            or len(set(order)) != width
        ):
            raise ValueError(
                "Each det_orders entry must be a complete permutation of view detectors"
            )


def _native_configuration(binding, dem, settings, matrix):
    import tesseract_decoder as api

    if "dem" in settings:
        raise ValueError("The selected view owns the Tesseract dem")
    supplied_orders = settings.get("det_orders")
    if supplied_orders is not None:
        _verify_orders(supplied_orders, dem.num_detectors)
    kwargs = {key: _parameter_value(value, api) for key, value in settings.items()}
    method = kwargs.get("det_order_method")
    if method is not None:
        order_enum = getattr(getattr(api, "utils", None), "DetectorOrderMethod", None)
        enum_value = method if type(method) is order_enum else _enum(method, order_enum)
        if matrix and enum_value.name == "Coordinate":
            raise ValueError(
                "Coordinate detector order requires the tesseract_upstream native DEM route"
            )
        kwargs["det_order_method"] = enum_value
    try:
        config = binding.TesseractConfig(dem=dem, **kwargs)
    except TypeError as error:
        # Pybind reports signatures on argument errors, but this is only
        # diagnostic. Future signatures still reach the native constructor.
        signatures = str(error).partition("Invoked with:")[0]
        exposed = set(re.findall(r"\b([A-Za-z_]\w*):", signatures))
        unknown = settings.keys() - exposed if "dem" in exposed else ()
        if unknown:
            raise ValueError(
                f"Installed TesseractConfig rejected unsupported keywords {sorted(unknown)}"
            ) from error
        names = ", ".join(sorted(settings))
        raise ValueError(
            f"Installed TesseractConfig rejected a keyword or value type in ({names})"
        ) from error
    # The ensemble implementation converts beam to size_t and uses beam + 1
    # and an int order count when climbing. Get scalar values from the binding.
    if not 0 <= config.det_beam <= _MAX_NATIVE_INDEX - int(config.beam_climbing):
        raise ValueError("det_beam is outside the native search integer range")
    count = settings.get("num_det_orders")
    if config.beam_climbing and (
        (supplied_orders and len(supplied_orders) > _MAX_NATIVE_INDEX)
        or (count is not None and count > _MAX_NATIVE_INDEX)
    ):
        raise ValueError("detector order count is outside the native beam climbing integer range")
    return config, kwargs


def _effective_settings(config, requested):
    # Config exposes pybind properties for the effective values, including
    # values resolved during compilation. Let the constructor check keywords
    # and fail explicitly if a supplied option cannot be audited afterwards.
    fields = {
        name
        for name, value in vars(type(config)).items()
        if not name.startswith("_") and isinstance(value, property)
    }
    fields.update(requested)
    settings = {}
    for name in sorted(fields - _CONFIG_INPUTS):
        try:
            settings[name] = _public_value(getattr(config, name))
        except (AttributeError, TypeError) as error:
            if name in requested:
                raise ValueError(
                    f"Cannot audit the effective Tesseract setting {name!r}"
                ) from error
    return settings


def _order_generation(config, kwargs, orders, implementation):
    if kwargs.get("det_orders"):
        if orders != kwargs["det_orders"]:
            raise ValueError("Native Tesseract changed the supplied detector permutations")
        return None
    defaults = (
        {"det_order_method": "Index", "seed": 2384753}
        if implementation["source_commit"] == _AUDITED_SOURCE
        else {}
    )
    realized = {"num_det_orders": len(orders)}
    if kwargs.get("num_det_orders") not in (None, len(orders)):
        raise ValueError("Native Tesseract changed the requested detector order count")
    for name in ("det_order_method", "seed"):
        value = getattr(config, name, None)
        if value is None:
            value = kwargs.get(name)
        realized[name] = _public_value(defaults.get(name) if value is None else value)
    return realized


def _records_digest(records):
    digest = hashlib.sha256()
    for record in records:
        digest.update(json.dumps(record, separators=(",", ":"), allow_nan=False).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def _verify_model(native, original, retained, matrix):
    if matrix and original != retained:
        raise ValueError(
            "Native Tesseract changed the shared matrix variables, priors or ordinals. "
            "Use the tesseract_upstream native DEM route."
        )
    if native.config.merge_errors:
        by_support = {row[1:]: index for index, row in enumerate(retained)}
        if len(by_support) != len(retained):
            raise ValueError("Merged native Tesseract model retained duplicate symptoms")
        ordinals = [by_support.get(row[1:]) for row in original]
    else:
        expected = [row for row in original if row[0] > 0]
        if expected != retained:
            raise ValueError(
                "Native Tesseract changed nonzero unmerged error variables or ordinals"
            )
        ordinal = iter(range(len(retained)))
        ordinals = [next(ordinal) if prior > 0 else None for prior, _, _ in original]

    first_ordinals = {}
    for ordinal, index in enumerate(ordinals):
        if index is not None:
            first_ordinals.setdefault(index, ordinal)
    if list(first_ordinals) != list(range(len(retained))):
        raise ValueError("Native Tesseract did not retain original first-occurrence order")

    errors = native.errors
    if len(errors) != len(retained):
        raise ValueError("Native Tesseract error list differs from its compiled DEM")
    costs = []
    for index, ((prior, detectors, observables), error) in enumerate(
        zip(retained, errors, strict=True)
    ):
        symptom = error.symptom
        expected_cost = -math.inf if prior == 1 else math.log1p(-prior) - math.log(prior)
        cost = error.likelihood_cost
        if (
            symptom.detectors != sorted(detectors)
            or symptom.observables != sorted(observables)
            or not math.isclose(cost, expected_cost, rel_tol=4e-15, abs_tol=4e-15)
        ):
            raise ValueError(
                f"Native Tesseract error {index} does not match its compiled prior/support"
            )
        costs.append(cost)
    for ordinal, index in enumerate(ordinals):
        try:
            cost = native.cost_from_errors([ordinal])
        except ValueError:
            if index is None:
                continue
            raise ValueError(f"Native Tesseract lost original error ordinal {ordinal}") from None
        if index is None or cost != costs[index]:
            raise ValueError(
                f"Cannot verify native Tesseract mapping for original error ordinal {ordinal}"
            )
    return ordinals, frozenset(first_ordinals.values()), costs


def _compile(binding, implementation, raw_dem, dem, original, settings, matrix):
    from qec_decoder_sim.dem_manager.mechanisms import _flattened_events

    dimensions = (dem.num_detectors, dem.num_observables)
    if max(*dimensions, dem.num_errors) > _MAX_NATIVE_INDEX:
        raise ValueError(
            "Tesseract input exceeds the native detector, observable or error index range"
        )
    initial, kwargs = _native_configuration(binding, dem, settings, matrix)
    native = initial.compile_decoder()
    if (
        not callable(native.decode_to_errors)
        or not callable(native.cost_from_errors)
        or not callable(native.get_observables_from_errors)
        or type(native.low_confidence_flag) is not bool
    ):
        raise ImportError("Missing the public scalar Tesseract result interface")
    config = native.config
    retained_dem = config.dem
    if (native.num_detectors, native.num_observables) != dimensions or (
        retained_dem.num_detectors,
        retained_dem.num_observables,
    ) != dimensions:
        raise ValueError(
            "Native Tesseract changed the selected view detector or observable dimensions"
        )
    effective = _effective_settings(config, kwargs)
    orders = config.det_orders
    if not orders:
        raise ValueError("Native Tesseract compiled without detector orders")
    if config.beam_climbing and len(orders) > _MAX_NATIVE_INDEX:
        raise ValueError("detector order count is outside the native beam climbing integer range")
    _verify_orders(orders, dem.num_detectors)
    generation = _order_generation(config, kwargs, orders, implementation)
    if matrix and generation is not None and generation["det_order_method"] in (None, "Coordinate"):
        raise ValueError(
            "The shared matrix route requires a verified coordinate-free detector order. "
            "Use the tesseract_upstream native DEM route for Coordinate orders."
        )
    retained = list(_flattened_events(retained_dem, allow_separators=True))
    if len(original) != dem.num_errors or len(retained) != retained_dem.num_errors:
        raise ValueError("Cannot verify flattened Tesseract error ordinals")
    ordinals, representatives, costs = _verify_model(native, original, retained, matrix)
    retained_model = {
        "num_detectors": dem.num_detectors,
        "num_observables": dem.num_observables,
        "num_errors": len(retained),
        "num_detector_targets": sum(len(detectors) for _, detectors, _ in retained),
        "num_observable_targets": sum(len(observables) for _, _, observables in retained),
        "dem_sha256": hashlib.sha256(str(retained_dem).encode()).hexdigest(),
        "prior_model_sha256": _records_digest(
            (prior.hex(), sorted(detectors), sorted(observables), cost.hex())
            for (prior, detectors, observables), cost in zip(retained, costs, strict=True)
        ),
    }
    receipt = {
        "schema_version": 1,
        "input_dem_sha256": hashlib.sha256(raw_dem.encode()).hexdigest(),
        "implementation": implementation,
        "effective_settings": effective,
        "detector_orders": orders,
        "num_detector_orders": len(orders),
        "order_generation": generation,
        "retained_model": retained_model,
        "ordinal_mapping": {
            "returned_index_domain": "original-flattened-dem",
            "num_original_errors": len(original),
            "num_dropped_ordinals": ordinals.count(None),
            "original_to_retained_sha256": _records_digest(ordinals),
        },
    }
    weight_artifact = (
        None
        if matrix
        else {
            "schema_version": 1,
            "formula": "prior_log_odds_sum",
            "variable_domain": _WEIGHT_DOMAIN,
            "probability_source": _WEIGHT_SOURCE,
            "retained_model": retained_model,
        }
    )
    return native, original, representatives, receipt, weight_artifact


def _decode(native, original, representatives, syndrome, matrix):
    import numpy as np

    indices = native.decode_to_errors(syndrome)
    confidence = native.low_confidence_flag
    if (
        not isinstance(indices, (list, tuple))
        or any(type(index) is not int or index not in representatives for index in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("Native Tesseract returned invalid original error indices")
    if type(confidence) is not bool:
        raise ValueError("Invalid native low_confidence_flag")
    if matrix:
        return indices, confidence, None, None, None
    observations = native.get_observables_from_errors(indices)
    cost = native.cost_from_errors(indices)
    detectors: set[int] = set()
    observables: set[int] = set()
    for index in indices:
        _, detector_support, observable_support = original[index]
        detectors.symmetric_difference_update(detector_support)
        observables.symmetric_difference_update(observable_support)
    if (
        len(observations) != native.num_observables
        or any(type(value) is not bool for value in observations)
        or {index for index, value in enumerate(observations) if value} != observables
        or type(cost) is not float
        or math.isnan(cost)
    ):
        raise ValueError(
            "Native Tesseract prediction or cost violates the verified ordinal mapping"
        )
    return indices, confidence, observations, cost, detectors == set(np.flatnonzero(syndrome))


def _constrain(parent: int, address_space: int) -> None:
    import resource

    # The synchronous caller owns the child. On abrupt parent exit the kernel
    # stops native work even if the process is in the middle of one search.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0):  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "Cannot set Tesseract's parent-death signal")
    if os.getppid() != parent:
        sys.exit(1)
    inherited, _ = resource.getrlimit(resource.RLIMIT_AS)
    limit = address_space if inherited == resource.RLIM_INFINITY else min(address_space, inherited)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _memory():
    page_size = os.sysconf("SC_PAGE_SIZE")
    with open("/proc/self/statm", encoding="ascii") as status:
        vms, rss, *_ = map(int, status.readline().split())
    return vms * page_size, rss * page_size


def _admit(address_space, vms):
    import resource

    if type(address_space) is not int or address_space <= 0:
        raise ValueError("Tesseract process admission requires a positive workspace in bytes")
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min(address_space, hard)
    if vms > limit:
        raise ValueError(f"Tesseract occupies {vms} address-space bytes, admitted {limit}")
    resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    return limit


def _receipt_digest(receipt):
    return hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _serve(connection: Connection, parent: int, address_space: int) -> None:
    with connection:
        try:
            _constrain(parent, address_space)
            initialization, expected_receipt = connection.recv()
            if initialization is None:
                _, origin, implementation = _extension()
                connection.send(("ok", (origin, implementation, None, None, None, _memory())))
                return

            import numpy as np
            import stim

            from qec_decoder_sim.dem_manager.mechanisms import _flattened_events

            # Parse and audit the physical priors in the original floating-point
            # environment before importing a binding that can change it.
            raw_dem, settings, matrix = initialization
            dem = stim.DetectorErrorModel(raw_dem)
            original = list(_flattened_events(dem, allow_separators=True))
            smallest = min((prior for prior, _, _ in original if prior > 0), default=1.0)
            binding, origin, implementation = _extension()
            if smallest == 0:
                raise ValueError("Official Tesseract flushes subnormal input priors to zero")
            native, original, representatives, receipt, weight_artifact = _compile(
                binding, implementation, raw_dem, dem, original, settings, matrix
            )
            del dem
            receipt_hash = _receipt_digest(receipt)
            if expected_receipt is not None:
                if receipt_hash != expected_receipt:
                    raise ValueError("Native Tesseract receipt differs from the prepared case")
                del receipt["detector_orders"]
            if matrix:
                original = None
            width = native.num_detectors
            connection.send(
                ("ok", (origin, implementation, receipt, receipt_hash, weight_artifact, _memory()))
            )
            del initialization, raw_dem, settings, receipt, weight_artifact
            workspace = connection.recv()
            vms, rss = _memory()
            connection.send(("ok", (_admit(workspace, vms), vms, rss)))
            while True:
                packet = connection.recv_bytes(width)
                if len(packet) != width:
                    raise ValueError("Incorrect Tesseract syndrome width")
                syndrome = np.frombuffer(packet, dtype=np.bool_)
                connection.send(
                    ("ok", _decode(native, original, representatives, syndrome, matrix))
                )
        except (BrokenPipeError, EOFError):
            return
        except (
            AttributeError,
            ImportError,
            IndexError,
            MemoryError,
            OSError,
            OverflowError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            kind = "import" if isinstance(error, (AttributeError, ImportError)) else "error"
            connection.send((kind, f"{type(error).__name__}: {str(error)[:4096]}"))


def _close(connection: Connection, process: subprocess.Popen) -> None:
    connection.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class NativeProcess:
    """A private child owns one native decoder and handles one syndrome at a time."""

    def __init__(
        self, address_space: int, initialization=None, *, expected_receipt_sha256: str | None = None
    ) -> None:
        parent, child = Pipe()
        try:
            descriptor = child.fileno()
            environment = {**os.environ, **dict.fromkeys(_THREAD_VARS, "1")}
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    str(descriptor),
                    str(os.getpid()),
                    str(address_space),
                ],
                pass_fds=(descriptor,),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=environment,
            )
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self._connection = parent
        self._process = process
        self._finalizer = finalize(self, _close, parent, process)
        self.address_space = address_space
        self._needs_admission = initialization is not None
        self._admitted = False
        try:
            parent.send((initialization, expected_receipt_sha256))
            (
                self.origin,
                self.implementation,
                self.receipt,
                self.receipt_sha256,
                self.weight_artifact,
                (self.startup_vms_bytes, self.startup_rss_bytes),
            ) = self._read()
            self.version = self.implementation["version"]
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            kind, result = self._connection.recv()
        except (EOFError, OSError) as error:
            raise self._stopped() from error
        if kind == "import":
            raise ImportError(result)
        if kind == "error":
            raise ValueError(f"Official Tesseract process: {result}")
        return result

    def admit(self, address_space: int) -> None:
        """Set the final soft address-space limit once compilation is verified."""
        if not self._needs_admission:
            raise ValueError("Tesseract process admission requires one freshly compiled decoder")
        try:
            self._connection.send(address_space)
            self.address_space, self.startup_vms_bytes, self.startup_rss_bytes = self._read()
        except OSError as error:
            self.close()
            raise self._stopped() from error
        except BaseException:
            self.close()
            raise
        self._needs_admission = False
        self._admitted = True

    def decode(self, syndrome):
        if not self._admitted:
            raise ValueError("Tesseract process is not admitted for decoding")
        try:
            self._connection.send_bytes(syndrome.tobytes())
            return self._read()
        except OSError as error:
            self.close()
            raise self._stopped() from error
        except BaseException:
            self.close()
            raise

    def _stopped(self) -> RuntimeError:
        return RuntimeError(
            f"The official Tesseract process stopped (status {self._process.poll()}). "
            f"Check native compatibility and the {self.address_space}-byte address-space limit."
        )

    def close(self) -> None:
        self._finalizer()


def implementation_origins() -> dict[str, Path]:
    """Return the actual consumed extension without importing it in this process."""
    distribution()
    # This import-only child obeys inherited and cgroup limits. The estimate
    # for a compiled decoder is not a compatibility cutoff for other builds.
    child = NativeProcess(sys.maxsize)
    try:
        return {NATIVE_MODULE: Path(child.origin)}
    finally:
        child.close()


if __name__ == "__main__":
    # Anchor the same simulator sources when called from an installed or
    # editable package. -I blocks site-user and PYTHONPATH overrides.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    descriptor, parent_pid, memory_bytes = map(int, sys.argv[1:])
    _serve(Connection(descriptor), parent_pid, memory_bytes)
