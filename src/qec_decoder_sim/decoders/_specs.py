"""Registry specifications shared by preparation, workers and standalone clients."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

from ..decoder_api import RngIdentity
from ..decoder_api._context import _check_sample_set
from ..decoder_api._parameters import _freeze, _plain
from ..dem_manager import DemMatrixSpec


@dataclass(frozen=True, slots=True)
class DecoderRequirements:
    decomposed: bool = False
    color_coordinates: bool = False
    matrix_input: bool = False
    preserve_full_dem: bool = False

    def __post_init__(self) -> None:
        if type(self.matrix_input) is not bool:
            raise TypeError("matrix_input must be a boolean")

    def __setstate__(self, state: list) -> None:
        self.__init__(*state)


@dataclass(frozen=True, slots=True)
class DecoderSpec:
    """Requested adapter parameters and optional independent DEM preprocessing."""

    adapter: str
    parameters: Mapping[str, object] = field(default_factory=dict)
    metadata: tuple[str, ...] | None = None
    preprocessing: DemMatrixSpec | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.adapter, str) or not self.adapter:
            raise ValueError("Decoder adapter must be a nonempty name")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Decoder parameters must be a mapping")
        object.__setattr__(self, "parameters", _freeze(self.parameters, "decoder parameters"))
        if self.metadata is not None:
            if isinstance(self.metadata, str):
                raise ValueError("metadata must be a sequence of namespaced field names")
            names = tuple(self.metadata)
            if any(not isinstance(name, str) or not name for name in names):
                raise ValueError("metadata must contain nonempty field names")
            if len(set(names)) != len(names):
                raise ValueError("metadata selections must be unique")
            object.__setattr__(self, "metadata", names)
        if self.preprocessing is not None and not isinstance(self.preprocessing, DemMatrixSpec):
            raise TypeError("preprocessing must be a DemMatrixSpec")

    def __setstate__(self, state: list) -> None:
        self.__init__(*state)


@dataclass(frozen=True, slots=True)
class ResolvedDecoderSpec:
    """The complete immutable construction parameters for one scientific case."""

    adapter: str
    parameters: Mapping[str, object]
    metadata: tuple[str, ...] | None
    preprocessing: DemMatrixSpec | None
    profile: str
    randomness: RngIdentity
    implementation: Mapping[str, object]
    protocol_version: int
    sample_set_id: str | None = None

    def __post_init__(self) -> None:
        spec = DecoderSpec(self.adapter, self.parameters, self.metadata, self.preprocessing)
        object.__setattr__(self, "parameters", spec.parameters)
        object.__setattr__(self, "metadata", spec.metadata)
        if not isinstance(self.profile, str) or not self.profile:
            raise ValueError("profile must identify a versioned defaults policy")
        if type(self.protocol_version) is not int or self.protocol_version not in (1, 2):
            raise ValueError("Unsupported decoder protocol version")
        if not isinstance(self.randomness, RngIdentity):
            raise TypeError("randomness must be an RngIdentity")
        if not isinstance(self.implementation, Mapping):
            raise TypeError("implementation must be a mapping")
        object.__setattr__(
            self, "implementation", _freeze(self.implementation, "implementation receipt")
        )
        if self.sample_set_id is not None:
            _check_sample_set(self.sample_set_id)
        if self.randomness.policy == "mero-global-shot-v1" and self.sample_set_id is None:
            raise ValueError("mero-global-shot-v1 requires the prepared sample_set_id")

    def to_dict(self) -> dict:
        return {
            "adapter": self.adapter,
            "parameters": _plain(self.parameters),
            "metadata": _plain(self.metadata),
            "preprocessing": self.preprocessing.to_dict()
            if self.preprocessing is not None
            else None,
            "profile": self.profile,
            "randomness": asdict(self.randomness),
            "implementation": _plain(self.implementation),
            "protocol_version": self.protocol_version,
            "sample_set_id": self.sample_set_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ResolvedDecoderSpec:
        record = dict(data)
        preprocessing = record.get("preprocessing")
        if preprocessing is not None:
            record["preprocessing"] = DemMatrixSpec(**preprocessing)
        record["randomness"] = RngIdentity(**record["randomness"])
        return cls(**record)
