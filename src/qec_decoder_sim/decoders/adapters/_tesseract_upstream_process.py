"""Local synchronous process boundary for the published Tesseract extension."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import os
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
    if "+" in installed.version:
        raise ImportError(
            f"The upstream Tesseract adapter requires a public release, found {installed.version}"
        )
    return installed


def _extension():
    installed = distribution()
    from tesseract_decoder import tesseract

    try:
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
    except (AttributeError, OSError, StopIteration, TypeError, ValueError) as error:
        raise ImportError(f"Cannot verify the public Tesseract extension: {error}") from error
    return tesseract, str(origin), installed.version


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


def _serve(connection: Connection, parent: int, address_space: int) -> None:
    with connection:
        try:
            _constrain(parent, address_space)
            initialization = connection.recv()
            if initialization is None:
                _, origin, version = _extension()
                connection.send(("ok", (origin, version)))
                return

            import numpy as np
            import stim

            from qec_decoder_sim.decoders.adapters.tesseract import _verify_mapping

            binding, origin, version = _extension()
            raw_dem, order, settings = initialization
            dem = stim.DetectorErrorModel(raw_dem)
            native = binding.TesseractConfig(
                dem=dem, det_orders=[order], **settings
            ).compile_decoder()
            _verify_mapping(native, dem, order)
            config = native.config
            if any(getattr(config, key) != value for key, value in settings.items()):
                raise ValueError("Native Tesseract did not retain the resolved search settings")
            if (
                not callable(native.decode_to_errors)
                or type(native.low_confidence_flag) is not bool
            ):
                raise ValueError("Missing the public scalar Tesseract result interface")
            connection.send(("ok", (origin, version)))
            while True:
                packet = connection.recv_bytes(dem.num_detectors)
                if len(packet) != dem.num_detectors:
                    raise ValueError("Incorrect Tesseract syndrome width")
                syndrome = np.frombuffer(packet, dtype=np.bool_)
                indices = native.decode_to_errors(syndrome)
                confidence = native.low_confidence_flag
                if not isinstance(indices, (list, tuple)) or len(indices) > dem.num_errors:
                    raise ValueError("Invalid native correction index sequence")
                if type(confidence) is not bool:
                    raise ValueError("Invalid native low_confidence_flag")
                connection.send(("ok", (indices, confidence)))
        except (BrokenPipeError, EOFError):
            return
        except (
            AttributeError,
            ImportError,
            MemoryError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            kind = "import" if isinstance(error, ImportError) else "error"
            connection.send((kind, f"{type(error).__name__}: {error}"))


def _close(connection: Connection, process: subprocess.Popen) -> None:
    connection.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class NativeProcess:
    """A private child owns one native decoder and handles one syndrome at a time."""

    def __init__(self, address_space: int, initialization=None) -> None:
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
        try:
            parent.send(initialization)
            self.origin, self.version = self._read()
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

    def decode(self, syndrome):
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
            "Check native compatibility and the admitted memory and search limits."
        )

    def close(self) -> None:
        self._finalizer()


def implementation_origins() -> dict[str, Path]:
    """Return the actual consumed extension without importing it in this process."""
    distribution()
    child = NativeProcess(PROCESS_BYTES)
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
