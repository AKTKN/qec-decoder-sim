"""Exact source transition for legacy dataset identities after adapter relocation."""

from __future__ import annotations

import inspect
from pathlib import Path

from ._implementation import _file_hash

# The original factory/helper fingerprints are from simulator fe73e9215654.
# See platform integration evidence for the adapter parity and continuation tests.
_PACKAGE = Path(__file__).resolve().parents[1]
_SHARED = (
    "benchmark/adapters/__init__.py",
    "benchmark/config.py",
    "benchmark/models.py",
    "decoder_api/__init__.py",
    "decoder_api/_types.py",
    "decoder_api/_parameters.py",
    "decoders/_compile.py",
    "decoders/_specs.py",
    "decoders/registry.py",
)
_MOVED = {
    "chromobius": ("decoders/adapters/chromobius.py",),
    "chromobius_stock": (
        "decoders/adapters/chromobius_stock.py",
        "decoders/adapters/chromobius.py",
    ),
    "paper_relay_check_matrices": (
        "decoders/adapters/paper_relay.py",
        "decoders/profiles.py",
        "decoders/adapters/relay.py",
        "decoders/adapters/_paper_relay_vendor/__init__.py",
        "decoders/adapters/_paper_relay_vendor/beliefmatching_checks.py",
        "decoders/adapters/_paper_relay_vendor/relay_priors.py",
    ),
    "pymatching": ("decoders/adapters/pymatching.py",),
    "relay_bp": (
        "decoders/adapters/relay.py",
        "decoders/profiles.py",
        "decoders/adapters/_raw_dem.py",
    ),
    "relay_bp_matrix": (
        "decoders/adapters/relay_matrix.py",
        "decoders/profiles.py",
        "decoders/adapters/relay.py",
    ),
}
_AUDITED_CURRENT = {
    "benchmark/adapters/__init__.py": "1f5aead4df51087f0a67c7370eeb50e0d3852caf3cc6e3719b19a9f1d5cb309a",
    "benchmark/config.py": "db5678b3179c9175641ad8d8dd62b2a0097d11745fb575c32937eaef61349bc0",
    "benchmark/models.py": "0c8d6de24b6a8fba38f44ba5664cf0046db360a95dc522034ad7a91a174ec116",
    "decoder_api/__init__.py": "50898b96a323839f72ee0c3e23c2e6f2453f866293e251ce992860f5ad44fc9f",
    "decoder_api/_parameters.py": "22132205c6722ab24d19906e0be2e53273013f0408c85d3105e90c2fb1725963",
    "decoder_api/_types.py": "e0d36770890664121112b7b2771fb20f89d09159ed3f4bcae46c6b5f40dc9b36",
    "decoders/_compile.py": "238a0fd7768f3ff5168fcd07f8ddfcf8c87673d0d9c1f5341f32692a1b62a92f",
    "decoders/_specs.py": "e5c01b9aacc74ef3b69617649767d9f720102d62c1166357f6a40cbc11a92a1f",
    "decoders/adapters/_paper_relay_vendor/__init__.py": "4346745fb030fe314a6a97dc4f3b6ffd53b10d39bbff92b79246819e896b7f53",
    "decoders/adapters/_paper_relay_vendor/beliefmatching_checks.py": "4e9add487f42da62b5750b64f6265e5afcf8f929e07cdf79bd4339c82115ff43",
    "decoders/adapters/_paper_relay_vendor/relay_priors.py": "4764034b4309134692adb445b2830216e6e9190526e9142c81675ff3f04a6eed",
    "decoders/adapters/_raw_dem.py": "306d53a4048f51b0a5e087d13e72eaba61c2a8d9f88022b815dfb5f9a59d36e8",
    "decoders/adapters/chromobius.py": "0278a1b20fead0e5d417c6a554e89a291c714abb2176cdae2204625541a5bebf",
    "decoders/adapters/chromobius_stock.py": "f9d199660a22d74f2e43645fe3e41cc5a7be01591ffece93c9609e53a45aebc4",
    "decoders/adapters/paper_relay.py": "cbf4606f49a8c867aa604ecc53a2859fad33b4000c0a3b46bc239263ab950115",
    "decoders/adapters/pymatching.py": "c47c6bb2b8678ad2c7597bdd62cf97e517884b23994a2bc66be16b292a4ea741",
    "decoders/adapters/relay.py": "82d006e19a23b57a91c1b0fce70daedf86e7d0b8bc298b9757257beecacd3393",
    "decoders/adapters/relay_matrix.py": "a0eada21dc8d7c64c89f2771aef43caf43816eb28906f437cb7e4bf2f89ef028",
    "decoders/profiles.py": "c3fb1863cd55ae30a4348aa4ada56956a9a9056d77ef4f6071b568fac42be893",
    "decoders/registry.py": "8841b47d578ffa73b03e262c2ad70e9f6f616859573836de35a965c921283368",
}
_PREDECESSOR = {
    "chromobius": {
        "factory": "qec_decoder_sim.benchmark.adapters.chromobius:create_chromobius",
        "factory_sha256": "b4e4c6cc9208c979750ac4dbeab07566b4f4718134cd8cdd4bb69cad893a2773",
        "source_hashes": {},
    },
    "chromobius_stock": {
        "factory": "qec_decoder_sim.benchmark.adapters.chromobius_stock:create_chromobius_stock",
        "factory_sha256": "d922cd0632eb678e44c1772db442c1c3c21afb89219c0f0abbf2f668db817271",
        "source_hashes": {
            "adapters/chromobius.py": "b4e4c6cc9208c979750ac4dbeab07566b4f4718134cd8cdd4bb69cad893a2773"
        },
    },
    "paper_relay_check_matrices": {
        "factory": "qec_decoder_sim.benchmark.adapters.paper_relay:create_paper_relay",
        "factory_sha256": "1914773036a43e46aa2b1beae61c511798eae65ed36bf209788b617bccfd0ab2",
        "source_hashes": {
            "adapters/_paper_relay_vendor/__init__.py": "4346745fb030fe314a6a97dc4f3b6ffd53b10d39bbff92b79246819e896b7f53",
            "adapters/_paper_relay_vendor/beliefmatching_checks.py": "4e9add487f42da62b5750b64f6265e5afcf8f929e07cdf79bd4339c82115ff43",
            "adapters/_paper_relay_vendor/relay_priors.py": "4764034b4309134692adb445b2830216e6e9190526e9142c81675ff3f04a6eed",
            "adapters/relay.py": "a1a8c86405d09619eac5e39fcb899631daa98675acd480ac4b9fb3ed63bee51c",
            "dem.py": "964f1054d476913b69f999ce2dff15fe1621438ab9f546b81dcf4393600e3561",
        },
    },
    "pymatching": {
        "factory": "qec_decoder_sim.benchmark.adapters.pymatching:create_pymatching",
        "factory_sha256": "c1c2b4b3648e91233b28d298a189d8c613d6289681959b91f94b22fc28336dd6",
        "source_hashes": {},
    },
    "relay_bp": {
        "factory": "qec_decoder_sim.benchmark.adapters.relay:create_relay",
        "factory_sha256": "a1a8c86405d09619eac5e39fcb899631daa98675acd480ac4b9fb3ed63bee51c",
        "source_hashes": {
            "dem.py": "964f1054d476913b69f999ce2dff15fe1621438ab9f546b81dcf4393600e3561"
        },
    },
    "relay_bp_matrix": {
        "factory": "qec_decoder_sim.benchmark.adapters.relay_matrix:create_relay_matrix",
        "factory_sha256": "9f3fa638e6c25746289a47ff7b42a1f09bc131d4c474dc768f409f1237d7fed6",
        "source_hashes": {
            "adapters/relay.py": "a1a8c86405d09619eac5e39fcb899631daa98675acd480ac4b9fb3ed63bee51c"
        },
    },
}


def moved_source_hashes(adapter: str) -> dict[str, str]:
    """Hash the moved factory and its transitive protocol-1 implementation files."""
    return {path: _file_hash(_PACKAGE / path) for path in (*_SHARED, *_MOVED[adapter])}


def verified_legacy_source(adapter: str, factory) -> dict | None:
    """Recover historical source fields only for the reviewed byte-specific transition."""
    if adapter not in _MOVED:
        return None
    predecessor = _PREDECESSOR[adapter]
    source = inspect.getsourcefile(factory)
    if (
        source is None
        or Path(source).resolve() != _PACKAGE / _MOVED[adapter][0]
        or factory.__qualname__ != predecessor["factory"].partition(":")[2]
    ):
        return None
    expected = {path: _AUDITED_CURRENT[path] for path in (*_SHARED, *_MOVED[adapter])}
    if moved_source_hashes(adapter) != expected:
        return None
    return {**predecessor, "source_hashes": dict(predecessor["source_hashes"])}
