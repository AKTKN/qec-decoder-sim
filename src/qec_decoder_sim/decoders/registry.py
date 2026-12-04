"""Lazy registry and public compiler for built-in and importable decoder factories."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from importlib import import_module, metadata

import numpy as np
import stim

from ..decoder_api import (
    DecoderPointContext,
    ImplementationDependency,
    MetadataSchema,
    PreparedView,
    ResourceContext,
    ResourceEstimate,
    RngIdentity,
)
from ..decoder_api._parameters import _mapping, _plain
from ..dem_manager import DemMatrixSpec
from ._compile import (
    ContextDecoder,
    SelectedDecoder,
    validate_compiled,
    validate_view,
    with_matrix_model,
)
from ._implementation import implementation_record
from ._resources import chromobius_workspace, matching_workspace, relay_workspace
from ._specs import DecoderRequirements, DecoderSpec, ResolvedDecoderSpec
from .profiles import (
    CHROMOBIUS_STOCK,
    MATRIX_RELAY,
    PAPER_RELAY,
    RELAY_DEFAULTS,
    RELAY_METADATA,
    paper_relay_parameters,
    relay_parameters,
    validate_matrix_relay_preprocessing,
)

_ADAPTERS = "qec_decoder_sim.decoders.adapters"
_WRAPPER_SOURCES = (
    "qec_decoder_sim.decoder_api._context",
    "qec_decoder_sim.decoder_api._types",
    "qec_decoder_sim.decoders._compile",
)
_RELAY_SOURCES = ("qec_decoder_sim.decoders.profiles", f"{_ADAPTERS}.relay")
_RELAY_DEPS = (
    ImplementationDependency("relay-bp", "relay_bp"),
    ImplementationDependency("relay-bp", "relay_bp._relay_bp"),
)
_CHROMOBIUS_DEPS = (ImplementationDependency("chromobius", "chromobius"),)
_PUBLIC_TESSERACT_SOURCES = (
    f"{_ADAPTERS}.tesseract",
    f"{_ADAPTERS}._tesseract_upstream_process",
    f"{_ADAPTERS}._tesseract_upstream_resources",
    "qec_decoder_sim.dem_manager.mechanisms",
)
_TESSERACT_DEPS = (ImplementationDependency("tesseract-decoder", "tesseract_decoder"),)
_RELAY_ROLE = (("syndrome_consistent", "relay_bp.converged"),)
_RELAY_UNITS = (("relay_bp.iterations", "bp_iteration"),)


@dataclass(frozen=True, slots=True)
class _Adapter:
    id: str
    factory: str | Callable
    requirements: DecoderRequirements | Callable
    protocol_version: int = 2
    legacy_call: bool = False
    defaults: tuple[str, ...] | str | None = ()
    metadata_bytes: tuple[tuple[str, int], ...] = ()
    roles: tuple[tuple[str, str], ...] = ()
    units: tuple[tuple[str, str], ...] = ()
    sources: tuple[str, ...] = ()
    dependencies: tuple[ImplementationDependency, ...] = ()
    resolve: str | Callable | None = None
    estimate: str | Callable | None = None
    validate: Callable | None = None
    profile: str = "defaults-v1"
    aliases: tuple[str, ...] = ()
    check_installation: str | None = None
    isolated_origins: str | None = None
    native_case: bool = False
    import_only_probe: str | None = None


def _import_symbol(path: str):
    module, separator, name = path.partition(":")
    if not (module and separator and name and name.isidentifier()):
        raise ValueError(f"Unknown decoder adapter {path!r}; expected a builtin or module:factory")
    return getattr(import_module(module), name, None)


def _locate(value):
    return _import_symbol(value) if isinstance(value, str) else value


def _matching_parameters(parameters, view, _point, randomness):
    checked = _mapping(parameters, "pymatching", optional=("enable_correlations",))
    enabled = checked.get("enable_correlations", view.mode == "xyz")
    if type(enabled) is not bool:
        raise ValueError("enable_correlations must be a boolean")
    return {"enable_correlations": enabled}, _fixed_randomness(randomness)


def _fixed_randomness(randomness, *, seed=None):
    policy = "deterministic-v1" if seed is None else "relay-fixed-per-shot-v1"
    checked = _mapping(randomness or {}, "randomness", optional=("policy",))
    if checked.get("policy", policy) != policy:
        raise ValueError(f"The configured decoder uses RNG policy {policy}")
    return RngIdentity(policy, requested_seed=seed, effective_seed=seed)


def _relay_parameters(parameters, _view, _point, randomness):
    checked = _mapping(parameters, "Relay", optional=tuple(RELAY_DEFAULTS))
    resolved = relay_parameters(checked, "Relay")
    return resolved, _fixed_randomness(randomness, seed=resolved["seed"])


def _paper_parameters(parameters, _view, _point, randomness):
    resolved = paper_relay_parameters(parameters, PAPER_RELAY)
    return resolved, _fixed_randomness(randomness, seed=resolved["seed"])


def _no_parameters(parameters, _view, _point, randomness):
    return dict(_mapping(parameters, "decoder parameters")), _fixed_randomness(randomness)


def _paper_requirements(spec):
    return DecoderRequirements(
        decomposed=paper_relay_parameters(spec.parameters, PAPER_RELAY)["input_dem"] == "decomposed"
    )


def _matching_view(view):
    from .adapters.pymatching import _validate_decomposition

    dem = stim.DetectorErrorModel(view.decomposed_dem)
    if dem.num_detectors != view.num_detectors or dem.num_observables > view.num_observables:
        raise ValueError("PyMatching DEM dimensions disagree with the prepared view")
    _validate_decomposition(dem)


def _relay_view(view):
    model = view.matrix_model
    if model is not None:
        priors = model.priors
        valid = np.all((priors > 0) & (priors < 1))
    else:
        dem = stim.DetectorErrorModel(view.raw_dem)
        valid = (dem.num_detectors, dem.num_observables) == (
            view.num_detectors,
            view.num_observables,
        )
        if not valid:
            raise ValueError("Relay raw DEM dimensions do not match the prepared view")
        valid = all(
            0 < instruction.args_copy()[0] < 1
            and not any(target.is_separator() for target in instruction.targets_copy())
            for instruction in dem.flattened()
            if instruction.type == "error"
        )
    if not valid:
        raise ValueError("Relay requires raw mechanism probabilities strictly between 0 and 1")


def _chromobius_view(view):
    from .adapters.chromobius import _validated_view

    _validated_view(view)


def _stock_view(view):
    import chromobius

    from .adapters.chromobius_stock import CHROMOBIUS_RELEASE

    if getattr(chromobius, "__version__", None) != CHROMOBIUS_RELEASE or hasattr(
        chromobius, "original_prior_api_version"
    ):
        raise ValueError(f"Install the official chromobius=={CHROMOBIUS_RELEASE} wheel")
    _chromobius_view(view)


def _fork_view(view):
    import chromobius

    from .adapters.chromobius import ORIGINAL_PRIOR_API_VERSION

    if getattr(chromobius, "original_prior_api_version", None) != ORIGINAL_PRIOR_API_VERSION:
        raise ValueError(
            "chromobius requires the original-prior API fork; use chromobius_stock for upstream"
        )
    _chromobius_view(view)


_STANDARD = (
    _Adapter(
        "pymatching",
        f"{_ADAPTERS}.pymatching:create_pymatching",
        DecoderRequirements(decomposed=True),
        legacy_call=True,
        dependencies=tuple(
            ImplementationDependency("pymatching", module)
            for module in ("pymatching", "pymatching._cpp_pymatching", "pymatching.matching")
        ),
        resolve=_matching_parameters,
        estimate=matching_workspace,
        validate=_matching_view,
        profile="pymatching-defaults-v1",
    ),
    _Adapter(
        "relay_bp",
        f"{_ADAPTERS}.relay:create_relay",
        DecoderRequirements(),
        legacy_call=True,
        defaults=RELAY_METADATA,
        metadata_bytes=tuple(zip(RELAY_METADATA, (4, 1))),
        roles=_RELAY_ROLE,
        units=_RELAY_UNITS,
        sources=(*_RELAY_SOURCES, f"{_ADAPTERS}._raw_dem"),
        dependencies=_RELAY_DEPS,
        resolve=_relay_parameters,
        estimate=relay_workspace,
        validate=_relay_view,
        profile="relay-bp-defaults-v1",
    ),
    _Adapter(
        MATRIX_RELAY,
        f"{_ADAPTERS}.relay_matrix:create_relay_matrix",
        DecoderRequirements(matrix_input=True),
        legacy_call=True,
        defaults=RELAY_METADATA,
        metadata_bytes=tuple(zip(RELAY_METADATA, (4, 1))),
        roles=_RELAY_ROLE,
        units=_RELAY_UNITS,
        sources=_RELAY_SOURCES,
        dependencies=_RELAY_DEPS,
        resolve=_relay_parameters,
        estimate=relay_workspace,
        validate=_relay_view,
        profile="relay-bp-matrix-defaults-v1",
    ),
    _Adapter(
        PAPER_RELAY,
        f"{_ADAPTERS}.paper_relay:create_paper_relay",
        _paper_requirements,
        legacy_call=True,
        defaults=RELAY_METADATA,
        metadata_bytes=tuple(zip(RELAY_METADATA, (4, 1))),
        units=_RELAY_UNITS,
        roles=(("native_converged", "relay_bp.converged"),),
        sources=(
            *_RELAY_SOURCES,
            f"{_ADAPTERS}._paper_relay_vendor.beliefmatching_checks",
            f"{_ADAPTERS}._paper_relay_vendor.relay_priors",
        ),
        dependencies=_RELAY_DEPS,
        resolve=_paper_parameters,
        estimate=relay_workspace,
        profile="paper-relay-check-matrices-defaults-v1",
    ),
    _Adapter(
        "chromobius",
        f"{_ADAPTERS}.chromobius:create_chromobius",
        DecoderRequirements(color_coordinates=True),
        legacy_call=True,
        dependencies=_CHROMOBIUS_DEPS,
        resolve=_no_parameters,
        estimate=chromobius_workspace,
        validate=_fork_view,
        profile="chromobius-original-prior-v1",
    ),
    _Adapter(
        CHROMOBIUS_STOCK,
        f"{_ADAPTERS}.chromobius_stock:create_chromobius_stock",
        DecoderRequirements(color_coordinates=True),
        legacy_call=True,
        sources=(f"{_ADAPTERS}.chromobius",),
        dependencies=_CHROMOBIUS_DEPS,
        resolve=_no_parameters,
        estimate=chromobius_workspace,
        validate=_stock_view,
        profile="chromobius-stock-defaults-v1",
    ),
    _Adapter(
        "mero_bp_matrix",
        f"{_ADAPTERS}.mero:create_mero",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.mero:METADATA",
        dependencies=tuple(
            ImplementationDependency("mero-bp", module)
            for module in ("mero_bp._core", "mero_bp.decoder", "mero_bp.parameters")
        ),
        resolve=f"{_ADAPTERS}.mero:resolve_mero",
        estimate=f"{_ADAPTERS}.mero:estimate_mero",
        profile="mero-bp-matrix-defaults-v1",
    ),
    _Adapter(
        "priortilt_matrix",
        f"{_ADAPTERS}.priortilt:create_priortilt",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.priortilt:METADATA",
        sources=(f"{_ADAPTERS}._matrix_score",),
        dependencies=(
            ImplementationDependency("priortilt-rs", "priortilt_rs"),
            ImplementationDependency("priortilt-rs", "priortilt_rs.priortilt_rs"),
        ),
        resolve=f"{_ADAPTERS}.priortilt:resolve_priortilt",
        estimate=f"{_ADAPTERS}.priortilt:estimate_priortilt",
        profile="priortilt-matrix-defaults-v1",
    ),
    _Adapter(
        "beamsearch_matrix",
        f"{_ADAPTERS}.beamsearch:create_beamsearch",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.beamsearch:METADATA",
        sources=(f"{_ADAPTERS}._matrix_score",),
        dependencies=(
            ImplementationDependency("beam-search-decoder", "beam_search_decoder"),
            ImplementationDependency("beam-search-decoder", "beam_search_decoder._beam_search_decoder"),
        ),
        resolve=f"{_ADAPTERS}.beamsearch:resolve_beamsearch",
        estimate=f"{_ADAPTERS}.beamsearch:estimate_beamsearch",
        profile="beamsearch-matrix-defaults-v1",
    ),
    _Adapter(
        "beamsearch_stock_matrix",
        f"{_ADAPTERS}.beamsearch_stock:create_beamsearch_stock",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.beamsearch_stock:METADATA",
        sources=(
            f"{_ADAPTERS}._beamsearch_stock_process",
            f"{_ADAPTERS}._beamsearch_stock_identity",
            "qec_decoder_sim.dem_manager.models",
        ),
        resolve=f"{_ADAPTERS}.beamsearch_stock:resolve_beamsearch_stock",
        estimate=f"{_ADAPTERS}.beamsearch_stock:estimate_beamsearch_stock",
        import_only_probe=f"{_ADAPTERS}.beamsearch_stock:probe_dependencies",
        profile="beamsearch-stock-public-v1",
    ),
    _Adapter(
        "tesseract_matrix",
        f"{_ADAPTERS}.tesseract:create_tesseract",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.tesseract:METADATA",
        sources=(f"{_ADAPTERS}._matrix_score", "qec_decoder_sim.dem_manager.transport"),
        dependencies=(ImplementationDependency("tesseract-decoder", "tesseract_decoder"),),
        resolve=f"{_ADAPTERS}.tesseract:resolve_tesseract",
        estimate=f"{_ADAPTERS}.tesseract:estimate_tesseract",
        profile="tesseract-matrix-defaults-v1",
        check_installation=f"{_ADAPTERS}.tesseract:check_installation",
    ),
    _Adapter(
        "tesseract_upstream_matrix",
        f"{_ADAPTERS}.tesseract_upstream:create_tesseract_upstream",
        DecoderRequirements(matrix_input=True),
        defaults=f"{_ADAPTERS}.tesseract_upstream:METADATA",
        sources=(*_PUBLIC_TESSERACT_SOURCES, f"{_ADAPTERS}._matrix_score",
                 "qec_decoder_sim.dem_manager.transport"),
        dependencies=_TESSERACT_DEPS,
        resolve=f"{_ADAPTERS}.tesseract_upstream:resolve_tesseract_upstream",
        estimate=f"{_ADAPTERS}.tesseract_upstream:estimate_tesseract_upstream",
        check_installation=f"{_ADAPTERS}.tesseract_upstream:check_installation",
        isolated_origins=f"{_ADAPTERS}.tesseract_upstream:implementation_origins",
        profile="tesseract-upstream-matrix-defaults-v2",
        native_case=True,
    ),
    _Adapter(
        "tesseract_upstream",
        f"{_ADAPTERS}.tesseract_upstream:create_tesseract_native",
        DecoderRequirements(preserve_full_dem=True),
        defaults=f"{_ADAPTERS}.tesseract_upstream:METADATA",
        sources=_PUBLIC_TESSERACT_SOURCES,
        dependencies=_TESSERACT_DEPS,
        resolve=f"{_ADAPTERS}.tesseract_upstream:resolve_tesseract_native",
        estimate=f"{_ADAPTERS}.tesseract_upstream:estimate_tesseract_native",
        check_installation=f"{_ADAPTERS}.tesseract_upstream:check_installation",
        isolated_origins=f"{_ADAPTERS}.tesseract_upstream:implementation_origins",
        profile="tesseract-upstream-native-defaults-v1",
        native_case=True,
    ),
)


def _index(definitions):
    result = {}
    for entry in definitions:
        for key in (entry.id, *entry.aliases):
            if key in result:
                raise ValueError(f"Duplicate decoder adapter or alias {key!r}")
            result[key] = entry
    return result


_BY_NAME = _index(_STANDARD)


def adapter_ids() -> tuple[str, ...]:
    """List registered standard adapters without importing any native engines."""
    return tuple(definition.id for definition in _STANDARD)


def _definition(adapter: str) -> _Adapter:
    if adapter in _BY_NAME:
        return _BY_NAME[adapter]
    if adapter == "beamsearch_upstream_matrix":
        raise ValueError(
            "beamsearch_upstream_matrix was retired. Use the original simulator revision "
            "and decoder environment to resume that case, or prepare a new beamsearch_matrix "
            "case with a compatible external BeamSearch package."
        )
    factory = _import_symbol(adapter)
    if not callable(factory):
        raise TypeError(f"Decoder factory {adapter!r} does not resolve to a callable")
    protocol = getattr(factory, "protocol_version", 1)
    if type(protocol) is not int or protocol not in (1, 2):
        raise ValueError(f"Decoder {adapter} declares an unsupported protocol")
    dependencies = tuple(getattr(factory, "implementation_dependencies", ()))
    if any(not isinstance(dependency, ImplementationDependency) for dependency in dependencies):
        raise TypeError(f"Decoder {adapter} declares invalid implementation dependencies")
    if len(set(dependencies)) != len(dependencies):
        raise ValueError(f"Decoder {adapter} declares duplicate implementation dependencies")
    schema = getattr(factory, "metadata_schema", None)
    if schema is not None and not isinstance(schema, MetadataSchema):
        raise TypeError(f"Decoder {adapter} must declare a MetadataSchema")
    return _Adapter(
        adapter,
        factory,
        getattr(factory, "requirements", DecoderRequirements(decomposed=True)),
        protocol_version=protocol,
        legacy_call=protocol == 1,
        defaults=schema.names if schema is not None else None,
        metadata_bytes=tuple(
            (item.name, np.dtype(item.dtype).itemsize * int(np.prod(item.trailing_shape)))
            for item in schema.fields
        )
        if schema is not None
        else (),
        sources=tuple(getattr(factory, "implementation_sources", ())),
        dependencies=dependencies,
        resolve=getattr(factory, "resolve_parameters", None),
        estimate=getattr(factory, "estimate_resources", None),
        profile="external-factory-defaults-v1",
    )


def resolve_factory(adapter: str):
    """Resolve an importable factory on the common registry."""
    try:
        factory = _locate(_definition(adapter).factory)
    except (ImportError, metadata.PackageNotFoundError) as error:
        raise ImportError(f"Decoder {adapter!r} could not load its factory: {error}") from error
    if not callable(factory):
        raise TypeError(f"Decoder factory {adapter!r} does not resolve to a callable")
    return factory


def _requirements(definition, spec):
    value = definition.requirements
    provided = value(spec) if callable(value) else value
    if not isinstance(provided, DecoderRequirements):
        raise TypeError(f"Invalid preparation requirements from {spec.adapter!r}")
    if spec.preprocessing is not None:
        if not provided.matrix_input:
            raise ValueError(f"{spec.adapter} does not support matrix preprocessing")
        if spec.preprocessing.input_dem == "decomposed":
            return replace(provided, decomposed=True)
    return provided


def decoder_requirements(spec: DecoderSpec, *, _legacy: bool = False) -> DecoderRequirements:
    """Describe required model derivatives without constructing a native decoder."""
    definition = _definition(spec.adapter)
    if definition.id == MATRIX_RELAY and (_legacy or spec.preprocessing is not None):
        validate_matrix_relay_preprocessing(spec.preprocessing)
    return _requirements(definition, spec)


def _receipt(definition):
    if definition.check_installation is not None:
        _locate(definition.check_installation)()
    try:
        factory = _locate(definition.factory)
        isolated_origins = _locate(definition.isolated_origins)
        record, origins = implementation_record(
            factory,
            sources=tuple(dict.fromkeys((*_WRAPPER_SOURCES, *definition.sources))),
            dependencies=definition.dependencies,
            isolated_origins=None if isolated_origins is None else isolated_origins(),
        )
        provenance = {}
        if definition.import_only_probe is not None:
            dependencies, loaded, provenance = _locate(definition.import_only_probe)()
            record["dependencies"].extend(dependencies)
            origins.update(loaded)
        return record, origins, provenance
    except (ImportError, OSError) as error:
        natives = ", ".join(sorted({dep.distribution for dep in definition.dependencies}))
        requirement = f" Install {natives} and its compatible native modules." if natives else ""
        raise ImportError(
            f"Decoder {definition.id!r} could not verify its implementation: {error}.{requirement}"
        ) from error


def verify_implementation_installation(resolved: ResolvedDecoderSpec) -> dict:
    """Authenticate a case and report actual origins and optional installation provenance."""
    definition = _definition(resolved.adapter)
    if (
        definition.profile != resolved.profile
        or definition.protocol_version != resolved.protocol_version
    ):
        raise ValueError(f"Decoder {resolved.adapter} profile or protocol changed")
    current, origins, provenance = _receipt(definition)
    if current != _plain(resolved.implementation):
        raise ValueError(
            f"Decoder {resolved.adapter} implementation differs from the prepared case"
        )
    installation = {"module_origins": origins}
    if provenance:
        installation["source_provenance"] = provenance
    return installation


def verify_implementation(resolved: ResolvedDecoderSpec) -> dict[str, str]:
    """Verify path-independent identity and return actual loaded origins for diagnostics."""
    return verify_implementation_installation(resolved)["module_origins"]


def _prepare(spec, view, definition):
    requirements = _requirements(definition, spec)
    validate_view(definition.id, view, requirements)
    if not view.num_observables:
        raise ValueError(f"{definition.id} requires at least one tracked observable")
    return with_matrix_model(view, spec.preprocessing)


def _metadata(definition, requested):
    defaults = _locate(definition.defaults)
    if isinstance(defaults, MetadataSchema):
        defaults = defaults.names
    if defaults is not None and requested is not None:
        unknown = set(requested) - set(defaults)
        if unknown:
            raise ValueError(f"Decoder {definition.id} does not support metadata {sorted(unknown)}")
    return defaults if requested is None else requested


def _resolve_parameters(definition, spec, view, point, randomness):
    resolver = _locate(definition.resolve)
    if resolver is None:
        if randomness:
            raise ValueError(
                f"Decoder {definition.id} does not declare a configurable randomness policy"
            )
        return spec.parameters, RngIdentity("factory-defined-v1")
    try:
        # Standard legacy wrappers resolve view-dependent options. New factories use point context.
        if definition.id in _BY_NAME and definition.legacy_call:
            return resolver(spec.parameters, view, point, randomness)
        return resolver(spec.parameters, point, randomness)
    except ImportError as error:
        raise ImportError(
            f"Decoder {definition.id!r} could not resolve parameters: {error}"
        ) from error


def resolve_decoder(
    spec: DecoderSpec,
    view: PreparedView,
    *,
    point: DecoderPointContext | None = None,
    randomness: Mapping[str, object] | None = None,
    profile: str = "defaults",
) -> ResolvedDecoderSpec:
    """Resolve scientific parameters and loaded implementation before execution."""
    if not isinstance(spec, DecoderSpec):
        raise TypeError("spec must be a DecoderSpec")
    if point is not None and not isinstance(point, DecoderPointContext):
        raise TypeError("point must be a DecoderPointContext")
    if randomness is not None:
        _mapping(randomness, "randomness", optional=("policy", "rng_stream_id"))
    definition = _definition(spec.adapter)
    profiles = {"defaults", definition.profile}
    if definition.id == "tesseract_upstream_matrix":
        profiles.add("tesseract-upstream-matrix-defaults-v1")
    if profile not in profiles:
        raise ValueError(f"Decoder {spec.adapter} does not support profile {profile!r}")
    if _requirements(definition, spec).matrix_input and spec.preprocessing is None:
        model = view.matrix_model
        spec = replace(spec, preprocessing=model.spec if model is not None else DemMatrixSpec())
    if definition.id == MATRIX_RELAY:
        validate_matrix_relay_preprocessing(spec.preprocessing)
    prepared = _prepare(spec, view, definition)
    implementation, _, _ = _receipt(definition)
    parameters, rng = _resolve_parameters(definition, spec, prepared, point, randomness)
    resolved = ResolvedDecoderSpec(
        definition.id,
        parameters,
        _metadata(definition, spec.metadata),
        spec.preprocessing,
        definition.profile,
        rng,
        implementation,
        definition.protocol_version,
        sample_set_id=point.sample_set_id if point is not None else None,
    )
    if not definition.native_case:
        _estimate(definition, prepared, resolved)
    return resolved


def _estimate(definition, view, resolved) -> ResourceEstimate:
    if definition.validate is not None:
        definition.validate(view)
    estimator = _locate(definition.estimate)
    output = view.num_observables + 8
    if resolved.metadata is not None:
        output += sum(size for name, size in definition.metadata_bytes if name in resolved.metadata)
    if estimator is None:
        return ResourceEstimate(
            None, None, output if resolved.metadata == () else None, None, "unavailable"
        )
    if definition.id in _BY_NAME and definition.legacy_call:
        return estimator(view, output)
    result = estimator(view, resolved)
    if not isinstance(result, ResourceEstimate):
        raise TypeError(f"Decoder {definition.id} did not return a ResourceEstimate")
    return result


def estimate_resources(resolved: ResolvedDecoderSpec, view: PreparedView) -> ResourceEstimate:
    """Validate model capabilities and describe bounded allocations independently of execution."""
    definition = _definition(resolved.adapter)
    return _estimate(definition, _prepare(resolved, view, definition), resolved)


def compile_resolved_decoder(
    resolved: ResolvedDecoderSpec,
    view: PreparedView,
    *,
    resources: ResourceContext | None = None,
    prepared_native: tuple[str, str | None] | None = None,
):
    """Construct a worker-local or standalone decoder from the exact resolved case."""
    installation = verify_implementation_installation(resolved)
    limits = ResourceContext() if resources is None else resources
    if not isinstance(limits, ResourceContext):
        raise TypeError("resources must be a ResourceContext")
    definition = _definition(resolved.adapter)
    prepared = _prepare(resolved, view, definition)
    if limits.max_workspace_bytes is not None and definition.legacy_call:
        estimate = _estimate(definition, prepared, resolved)
        if estimate.retained_bytes is None or estimate.retained_bytes > limits.max_workspace_bytes:
            raise ValueError(f"Decoder {resolved.adapter} exceeds the admitted workspace")
    factory = resolve_factory(resolved.adapter)
    if definition.native_case:
        decoder = factory(prepared, resolved, limits, prepared_native=prepared_native)
    elif definition.legacy_call:
        decoder = factory(prepared, resolved.parameters)
    else:
        decoder = factory(prepared, resolved, limits)
    descriptor = validate_compiled(resolved.adapter, decoder, prepared)
    if resolved.protocol_version == 1:
        return SelectedDecoder(decoder, descriptor, prepared, resolved)
    compiled = ContextDecoder(
        decoder,
        descriptor,
        prepared,
        resolved,
        legacy_call=definition.legacy_call,
        roles=definition.roles,
        units=definition.units,
    )
    if definition.native_case:
        if prepared_native is None:
            compiled.native_artifact = decoder.native_artifact
        compiled.resource_estimate = decoder.resource_estimate
    if definition.native_case or definition.import_only_probe is not None:
        compiled.close = decoder.close
    if "source_provenance" in installation:
        compiled.installation_witness = installation
    transport = getattr(decoder, "transport_artifact", None)
    if transport is not None:
        compiled.transport_artifact = transport
        compiled.transport_dem = decoder.transport_dem
    return compiled


def compile_decoder(
    spec: DecoderSpec,
    view: PreparedView,
    *,
    point: DecoderPointContext | None = None,
    randomness: Mapping[str, object] | None = None,
    profile: str = "defaults",
    resources: ResourceContext | None = None,
):
    """Resolve and compile once for repeated decoding without a campaign."""
    definition = _definition(spec.adapter)
    if _requirements(definition, spec).matrix_input and spec.preprocessing is None:
        spec = replace(
            spec, preprocessing=view.matrix_model.spec if view.matrix_model else DemMatrixSpec()
        )
    prepared = _prepare(spec, view, definition)
    resolved = resolve_decoder(spec, prepared, point=point, randomness=randomness, profile=profile)
    return compile_resolved_decoder(resolved, prepared, resources=resources)


def compile_legacy_decoder(spec, view, build_view):
    """Preserve protocol 1 and metadata selection for historical benchmark entry points."""
    definition = _definition(spec.adapter)
    if not definition.legacy_call or (
        definition.id not in _BY_NAME and definition.protocol_version != 1
    ):
        raise ValueError(f"Decoder {spec.adapter} requires the protocol-2 compilation API")
    requirements = decoder_requirements(spec, _legacy=True)
    validate_view(definition.id, view, requirements)
    prepared = build_view(view, spec.preprocessing)
    decoder = resolve_factory(spec.adapter)(prepared, spec.parameters)
    descriptor = validate_compiled(spec.adapter, decoder, prepared)
    requested = spec.metadata
    if requested is None and definition.id in _BY_NAME:
        requested = definition.defaults
    if requested is not None and set(descriptor.metadata_schema.names) != set(requested):
        raise ValueError(
            f"Decoder {spec.adapter} requested metadata {requested}, "
            f"but the factory declares {descriptor.metadata_schema.names}"
        )
    return decoder
