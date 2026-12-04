"""One supervised process for the unmodified public BeamSearch binding."""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from pathlib import Path
from weakref import finalize

PROCESS_BYTES = 384 * 1024**2
_THREAD_VARS = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "BLIS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def _constrain(parent_pid, address_space):
    import resource

    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0):  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "Cannot set BeamSearch's parent-death signal")
    if os.getppid() != parent_pid:
        return False
    limits = (address_space, *resource.getrlimit(resource.RLIMIT_AS))
    limit = min(value for value in limits if value != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    return True


def _serve(connection, parent_pid, address_space):
    with connection:
        try:
            if not _constrain(parent_pid, address_space):
                return
            initialization = connection.recv()

            from qec_decoder_sim.decoders.adapters._beamsearch_stock_identity import (
                stock_dependencies,
            )

            dependencies, origins, provenance = stock_dependencies(
                include_checkout=initialization is None
            )
            if initialization is None:
                connection.send(("ok", (dependencies, origins, provenance)))
                return

            import numpy as np
            from beam_search_decoder import BeamSearchDecoder

            checks, priors, settings, effective, expected = initialization
            if expected is not None and dependencies != expected:
                raise ValueError(
                    "BeamSearch stock modules changed between verification and startup"
                )

            def construct():
                # The upstream LDPC helper edits the CSR in place.
                decoder = BeamSearchDecoder(
                    pcm=checks.copy(), error_channel=priors.copy(), **settings
                )
                if (decoder.check_count, decoder.bit_count) != checks.shape:
                    raise ValueError("BeamSearch reports different compiled matrix dimensions")
                actual = {name: getattr(decoder, name) for name in effective}
                if actual != effective:
                    raise ValueError(
                        f"BeamSearch effective configuration changed: {actual}, expected {effective}"
                    )
                return decoder

            width, variables = checks.shape
            engine = construct()
            fresh = effective["initial_iters"] == 0
            connection.send(("ok", origins))
            while True:
                raw = connection.recv_bytes(width)
                if len(raw) != width:
                    raise ValueError("Incorrect BeamSearch syndrome width")
                syndrome = np.frombuffer(raw, dtype=np.uint8)
                if np.any(syndrome > 1):
                    raise ValueError("BeamSearch syndrome must be binary")
                if engine is None:
                    engine = construct()
                correction = np.asarray(engine.decode(syndrome))
                if (
                    correction.shape != (variables,)
                    or correction.dtype.kind not in "bui"
                    or np.any((correction != 0) & (correction != 1))
                ):
                    raise ValueError("BeamSearch returned a malformed correction")
                if fresh:
                    # The unmodified search can return a previous correction
                    # when no initial sweep rewrites its retained decoding.
                    engine = None
                connection.send(("ok", correction.astype(np.uint8, copy=False).tobytes()))
        except (EOFError, BrokenPipeError):
            return
        except (
            AttributeError,
            ImportError,
            MemoryError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            OverflowError,
        ) as error:
            kind = "import" if isinstance(error, ImportError) else "error"
            connection.send((kind, f"{type(error).__name__}: {str(error)[:4096]}"))


def _close(connection, process):
    connection.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class BeamSearchProcess:
    """Run serial public decode calls with binary IPC and bounded child memory."""

    def __init__(self, address_space, initialization=None):
        parent, child = Pipe()
        try:
            descriptor = child.fileno()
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
                env={**os.environ, **dict.fromkeys(_THREAD_VARS, "1")},
            )
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self._connection = parent
        self._process = process
        self._finalizer = finalize(self, _close, parent, process)
        self._address_space = address_space
        try:
            parent.send(initialization)
            self.startup = self._read()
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
            raise ValueError(f"BeamSearch stock child: {result}")
        return result

    def _stopped(self):
        self.close()
        return RuntimeError(
            f"BeamSearch stock process stopped (exit {self._process.returncode}, "
            f"{self._address_space} address-space bytes). Check the installed binding, "
            "the native input and the memory allocation."
        )

    def decode(self, syndrome):
        try:
            self._connection.send_bytes(syndrome.tobytes())
            return self._read()
        except OSError as error:
            raise self._stopped() from error
        except BaseException:
            self.close()
            raise

    def close(self):
        self._finalizer()


def probe_dependencies():
    """Inspect the actual import in a clean, isolated interpreter."""
    child = BeamSearchProcess(PROCESS_BYTES)
    try:
        return child.startup
    finally:
        child.close()


if __name__ == "__main__":
    source = str(Path(__file__).resolve().parents[3])
    if source not in sys.path:
        sys.path.insert(0, source)
    fd, ppid, memory = map(int, sys.argv[1:])
    _serve(Connection(fd), ppid, memory)
