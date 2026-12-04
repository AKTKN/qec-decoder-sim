"""Isolate the original BeamSearch extension behind one-shot binary requests."""

from __future__ import annotations

import json
import os
import pickle
import subprocess
import sys
from threading import Lock
from weakref import finalize


def _environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")

    # The upstream sparse node counter reads an uninitialized int. On the
    # supported glibc ABI, disable tcache and zero the allocator payloads.
    allocator = {"glibc.malloc.tcache_count": "0", "glibc.malloc.perturb": "255"}
    tunables = [
        setting
        for setting in environment.get("GLIBC_TUNABLES", "").split(":")
        if setting and setting.partition("=")[0] not in allocator
    ]
    environment["GLIBC_TUNABLES"] = ":".join(
        [*tunables, *(f"{name}={value}" for name, value in allocator.items())]
    )
    return environment


def dependency_origins(address_limit: int) -> dict[str, str]:
    try:
        data = subprocess.check_output(
            [sys.executable, "-I", "-B", __file__, str(address_limit), "--origins"],
            env=_environment(),
        )
    except subprocess.CalledProcessError as error:
        raise ImportError("upstream BeamSearch cannot load its public binding in isolation") from error
    return json.loads(data)


def _close(process: subprocess.Popen) -> None:
    try:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    finally:
        process.stdout.close()


class BeamSearchProcess:
    """Give an adapter one bounded subprocess with a fresh native engine per shot."""

    def __init__(self, matrix, priors, parameters, address_limit: int) -> None:
        self._width = matrix.shape[1]
        self._lock = Lock()
        process = subprocess.Popen(
            [sys.executable, "-I", "-B", __file__, str(address_limit)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=_environment(),
        )
        self._process = process
        self._close = finalize(self, _close, process)
        try:
            pickle.dump((matrix, priors, parameters), process.stdin, protocol=5)
            process.stdin.flush()
            if process.stdout.read(1) != b"\x01":
                raise RuntimeError("upstream BeamSearch process rejected the public binding or model")
        except BrokenPipeError as error:
            self._close()
            raise RuntimeError("upstream BeamSearch process failed to start") from error
        except BaseException:
            self._close()
            raise

    def decode(self, syndrome) -> bytes:
        process = self._process
        with self._lock:
            try:
                process.stdin.write(syndrome.tobytes())
                process.stdin.flush()
                result = process.stdout.read(self._width)
            except (BrokenPipeError, OSError) as error:
                self._close()
                raise RuntimeError("upstream BeamSearch process failed during a shot") from error
            if len(result) != self._width:
                self._close()
                raise RuntimeError(f"upstream BeamSearch process exited with status {process.returncode}")
            return result


def _set_address_limit(address_limit: int) -> None:
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min(value for value in (address_limit, soft, hard) if value != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _check_allocator() -> None:
    import ctypes

    library = ctypes.CDLL(None)
    library.malloc.argtypes = (ctypes.c_size_t,)
    library.malloc.restype = ctypes.c_void_p
    library.free.argtypes = (ctypes.c_void_p,)
    library.free.restype = None
    size = 136  # Upstream BpSparse size on the qualified LP64 ABI.
    pointer = library.malloc(size)
    if pointer is None:
        raise MemoryError("cannot probe the upstream BeamSearch allocator")
    ctypes.memset(pointer, 0x7F, size)
    library.free(pointer)
    pointer = library.malloc(size)
    if pointer is None:
        raise MemoryError("cannot probe the upstream BeamSearch allocator")
    try:
        if any(ctypes.string_at(pointer, size)):
            raise RuntimeError("upstream BeamSearch requires glibc zero-filled malloc allocations")
    finally:
        library.free(pointer)


def _public_binding():
    from beam_search_decoder import _beam_search_decoder as native

    if hasattr(native, "NATIVE_CONTRACT_VERSION") or not callable(
        getattr(getattr(native, "BeamSearchDecoder", None), "decode", None)
    ):
        raise RuntimeError("install the unmodified upstream BeamSearch distribution for this adapter")
    return native


def _run_worker(decoder_type) -> None:
    import numpy as np
    from scipy.sparse import csr_matrix

    source, sink = sys.stdin.buffer, sys.stdout.buffer
    matrix, priors, parameters = pickle.load(source)
    # The public LDPC conversion eliminates explicit zeros in place.
    matrix = matrix.copy()
    checks, columns = matrix.shape

    # Exercise the real public constructor keywords and result shape before
    # admitting a physical shot, independent of version suffixes.
    probe = decoder_type(
        csr_matrix([[1]], dtype=np.uint8),
        error_channel=np.array([0.1]),
        max_rounds=1,
        beam_width=1,
        num_results=1,
        initial_iters=1,
        iters_per_round=1,
    )
    if (probe.check_count, probe.bit_count) != (1, 1):
        raise RuntimeError("upstream BeamSearch binding reports unexpected matrix dimensions")
    for bit in (False, True):
        result = np.asarray(probe.decode(np.array([bit])))
        if result.shape != (1,) or result.dtype.kind not in "biu" or result[0] != bit:
            raise RuntimeError("upstream BeamSearch binding failed the public correction probe")
    del probe
    sink.write(b"\x01")
    sink.flush()

    while raw := source.read(checks):
        if len(raw) != checks:
            raise RuntimeError("upstream BeamSearch process received a partial syndrome")
        engine = decoder_type(matrix, error_channel=priors, **parameters)
        correction = np.asarray(engine.decode(np.frombuffer(raw, dtype=np.bool_)))
        if correction.shape != (columns,) or correction.dtype.kind not in "biu" or np.any(
            (correction != 0) & (correction != 1)
        ):
            raise RuntimeError("upstream BeamSearch returned a malformed correction")
        # Sparse teardown copies the entry block. Release it before the next
        # request and before replying so its memory is covered by this shot.
        del engine
        sink.write(correction.astype(np.uint8, copy=False).tobytes())
        sink.flush()


if __name__ == "__main__":
    _set_address_limit(int(sys.argv[1]))
    _check_allocator()
    extension = _public_binding()
    if sys.argv[2:] == ["--origins"]:
        import beam_search_decoder
        from ldpc.helpers import scipy_helpers

        modules = (beam_search_decoder, extension, scipy_helpers)
        print(json.dumps({module.__name__: module.__file__ for module in modules}))
    else:
        _run_worker(extension.BeamSearchDecoder)
