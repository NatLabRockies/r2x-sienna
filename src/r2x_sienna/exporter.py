import json
import math
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import orjson
from infrasys import Deterministic, TimeSeriesStorageType
from loguru import logger
from r2x_core import Plugin
from rust_ok import Err, Ok, Result

from r2x_sienna.models import HydroReservoir
from r2x_sienna.serialization import (
    fill_psy_safe_defaults,
    missing_psy_required_fields,
    serialize_component_to_psy,
)

from .plugin_config import SiennaExporterConfig

PARAMETRIZED_OUTPUT_TYPES = {"value_curve", "function_data", "loss"}
OUTPUT_METADATA = {"__metadata__", "internal"}
PARAMETRIZED_FIELDS = {"direction"}


def set_time_series_scaling_factor_multiplier(
    system: Any,
    owner: Any,
    name: str,
    function_name: str,
) -> None:
    """Associate a PowerSystems scaling function with an existing time series."""
    if not function_name:
        raise ValueError("function_name must not be empty")

    connection = system._time_series_mgr._metadata_store._con
    payload = {"__metadata__": {"module": "PowerSystems", "function": function_name}}
    updated = connection.execute(
        """
        UPDATE time_series_associations
        SET scaling_factor_multiplier = ?
        WHERE owner_uuid = ?
          AND name = ?
                    AND time_series_type IN (
                            'SingleTimeSeries',
                            'Deterministic',
                            'DeterministicSingleTimeSeries'
                    )
        """,
        (json.dumps(payload), str(owner.uuid), name),
    ).rowcount
    if not updated:
        raise ValueError(f"No time series named '{name}' is attached to {owner.name}")
    connection.commit()


def iter_supplemental_attributes(system: Any) -> Iterable[Any]:
    """Return iterable supplemental attributes from system manager APIs."""
    for manager_name in ("_supplemental_attribute_mgr", "_supplemental_attr_mgr", "_supplemental_mgr"):
        manager = getattr(system, manager_name, None)
        if manager is not None and hasattr(manager, "iter_all"):
            return list(manager.iter_all())

    for fn_name in ("iter_all_supplemental_attributes", "iter_supplemental_attributes"):
        fn = getattr(system, fn_name, None)
        if callable(fn):
            return list(fn())

    logger.debug("No supplemental attribute managers or methods found")
    return ()


def build_attr_to_components_map(system: Any) -> dict[Any, list[Any]]:
    """Build a reverse map from attribute uuid to list of associated components."""
    import sqlite3

    attr_to_components: dict[Any, list[Any]] = {}
    try:
        for component in system._component_mgr.iter_all():
            if not system.has_supplemental_attribute(component):
                continue
            for attr in system.get_supplemental_attributes_with_component(component):
                attr_uuid = getattr(attr, "uuid", None)
                if attr_uuid is not None:
                    attr_to_components.setdefault(attr_uuid, []).append(component)
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            logger.warning(
                "Supplemental attribute associations table not found ({}); associations will be empty", e
            )
        else:
            raise
    return attr_to_components


def serialize_single_supplemental_attribute(attr: Any) -> dict[str, Any] | None:
    """Serialize a single supplemental attribute to PSY format based on its type."""
    from r2x_sienna.models import (
        GeographicInfo,
        GeometricDistributionForcedOutage,
        ImpedanceCorrectionData,
    )

    internal = {
        "uuid": {"value": str(attr.uuid)},
        "ext": None,
        "units_info": None,
    }
    metadata = {
        "module": "InfrastructureSystems",
        "type": type(attr).__name__,
    }
    psy_metadata = {
        "module": "PowerSystems",
        "type": type(attr).__name__,
    }

    if isinstance(attr, GeographicInfo):
        return {
            "internal": internal,
            "geo_json": {
                "coordinates": list(attr.geo_json.coordinates),
                "type": attr.geo_json.type,
            },
            "__metadata__": metadata,
        }

    if isinstance(attr, GeometricDistributionForcedOutage):
        return {
            "internal": internal,
            "mean_time_to_recovery": attr.mean_time_to_recovery,
            "outage_transition_probability": attr.outage_transition_probability,
            "__metadata__": metadata,
        }

    if isinstance(attr, ImpedanceCorrectionData):
        return {
            "internal": internal,
            "table_number": attr.table_number,
            "impedance_correction_curve": {
                "points": [{"x": p.x, "y": p.y} for p in attr.impedance_correction_curve.points],
                "__metadata__": {
                    "module": "InfrastructureSystems",
                    "type": "PiecewiseLinearData",
                },
            },
            "transformer_winding": attr.transformer_winding.value,
            "transformer_control_mode": attr.transformer_control_mode.value,
            "__metadata__": psy_metadata,
        }

    logger.trace("No serializer defined for supplemental attribute type {}", type(attr).__name__)
    return None


def serialize_supplemental_attributes(system: Any) -> dict[str, Any]:
    """Serialize supplemental attributes to PSY format."""
    logger.debug("Serializing supplemental attributes to PSY format")
    t0 = time.perf_counter()

    serialized_items: list[dict[str, Any]] = []
    associations: list[dict[str, Any]] = []
    skipped = 0

    all_attrs = list(iter_supplemental_attributes(system))
    if not all_attrs:
        return {"attributes": [], "associations": []}

    attr_to_components = build_attr_to_components_map(system)
    logger.debug(
        "Built attr->component map: {} attributes with associations",
        len(attr_to_components),
    )

    for attr in all_attrs:
        sa_dict = serialize_single_supplemental_attribute(attr)
        if sa_dict is None:
            skipped += 1
            logger.trace("Skipped supplemental attribute {}", type(attr).__name__)
            continue

        serialized_items.append(sa_dict)

        for component in attr_to_components.get(attr.uuid, []):
            associations.append(
                {
                    "attribute_uuid": str(attr.uuid),
                    "attribute_type": type(attr).__name__,
                    "component_uuid": str(component.uuid),
                    "component_type": type(component).__name__,
                }
            )

    logger.info(
        "Serialized {} supplemental attributes with {} associations in {:.2f}s (skipped {})",
        len(serialized_items),
        len(associations),
        time.perf_counter() - t0,
        skipped,
    )
    return {"attributes": serialized_items, "associations": associations}


def find_non_finite_values(value: Any, path: str = "") -> list[str]:
    """Return paths of NaN or infinite floats, which JSON encoders silently write as null."""
    if isinstance(value, float):
        return [] if math.isfinite(value) else [f"{path}={value}"]
    if isinstance(value, dict):
        label = f"{path}[{value['name']!r}]" if path.endswith("components") and "name" in value else path
        return [
            found
            for key, item in value.items()
            for found in find_non_finite_values(item, f"{label}.{key}" if label else str(key))
        ]
    if isinstance(value, list):
        prefix = path if path.endswith("components") else f"{path}[]"
        return [found for item in value for found in find_non_finite_values(item, prefix)]
    return []


def default_system_information() -> dict[str, Any]:
    """Return default system information structure."""
    return {
        "internal": {
            "uuid": {"value": str(uuid4())},
            "ext": {},
            "units_info": None,
        },
        "units_settings": {
            "base_value": 100.0,
            "unit_system": "NATURAL_UNITS",
            "__metadata__": {"module": "InfrastructureSystems", "type": "SystemUnitsSettings"},
        },
        "frequency": 60.0,
        "runchecks": True,
        "metadata": {
            "name": None,
            "description": None,
            "__metadata__": {"module": "PowerSystems", "type": "SystemMetadata"},
        },
        "data_format_version": "5.0.0",
    }


class SiennaExporter(Plugin[SiennaExporterConfig]):
    """Sienna exporter class.

    Exports a System to Sienna PSY JSON format. Requires output_path in config.
    """

    def __init__(self) -> None:
        """Initialize with internal state only."""
        self.should_export_time_series: bool = True
        self.system_data: dict = {}
        self.output_json: dict = {}

    @property
    def output_path(self) -> Path:
        """Get output path from config."""
        return Path(self.config.output_path)

    def on_validate(self) -> Result[None, str]:
        """Validate export configuration.

        Returns
        -------
        Result[None, str]
            Ok(None) on success, Err() with error message on failure
        """
        logger.debug("Validating export config (output_path={})", self.output_path)
        if not self.output_path.parent.exists():
            logger.debug("Creating output directory: {}", self.output_path.parent)
            try:
                self.output_path.parent.mkdir(parents=True, exist_ok=True)
            except Exception as e:  # noqa: BLE001
                return Err(f"Failed to create output directory: {e}")

        return Ok(None)

    def on_export(self) -> Result[None, str]:
        """Export system to Sienna JSON format."""
        try:
            t0 = time.perf_counter()
            logger.info("Exporting system to Sienna PSY format: {}", self.output_path)

            system_information = self.system_data.get("system_information", default_system_information())
            self.output_json = {**system_information}
            self.output_json["data"] = self.system_data.get("data_information", {})

            logger.debug("Serializing components to PSY format")
            t_serialize = time.perf_counter()
            components: list[dict[str, Any]] = []
            skipped = 0
            for component in self.system._component_mgr.iter_all():
                serialized = serialize_component_to_psy(component)
                if serialized is not None:
                    components.append(serialized)
                    logger.trace(
                        "Serialized {} '{}'",
                        type(component).__name__,
                        getattr(component, "name", "<unnamed>"),
                    )
                else:
                    logger.trace(
                        "Skipped serialization of {} '{}'",
                        type(component).__name__,
                        getattr(component, "name", "<unnamed>"),
                    )
                    skipped += 1
            logger.info(
                "Serialized {} components in {:.2f}s (skipped {})",
                len(components),
                time.perf_counter() - t_serialize,
                skipped,
            )
            system_base_power = self.output_json.get("units_settings", {}).get(
                "base_value", self.config.system_base_power
            )
            assumed = [
                f"{item['__metadata__']['type']} '{item.get('name', '<unnamed>')}' ({', '.join(filled)})"
                for item in components
                if (filled := fill_psy_safe_defaults(item, system_base_power))
            ]
            if assumed:
                logger.warning(
                    "Assumed defaults for {} component(s) missing fields PowerSystems.jl requires: {}",
                    len(assumed),
                    "; ".join(assumed[:20]) + ("; ..." if len(assumed) > 20 else ""),
                )
            for item in components:
                if item.get("__metadata__", {}).get("type") == "PowerLoad":
                    base_power = item.get("base_power")
                    if (
                        not isinstance(base_power, int | float)
                        or not math.isfinite(base_power)
                        or base_power <= 0
                    ):
                        raise ValueError(
                            f"PowerLoad {item.get('name')!r} has invalid base power {base_power!r}"
                        )
                    for field in ("active_power", "reactive_power", "max_active_power", "max_reactive_power"):
                        if item.get(field) is not None:
                            item[field] /= base_power
            incomplete = [
                f"{item['__metadata__']['type']} '{item.get('name', '<unnamed>')}' ({', '.join(fields)})"
                for item in components
                if (fields := missing_psy_required_fields(item))
            ]
            if incomplete:
                logger.warning(
                    "{} component(s) lack fields PowerSystems.jl requires and have no safe default; "
                    "the file will not load in Julia until they are provided: {}",
                    len(incomplete),
                    "; ".join(incomplete[:20]) + ("; ..." if len(incomplete) > 20 else ""),
                )

            self.output_json["data"]["components"] = components

            supplemental_data = serialize_supplemental_attributes(self.system)
            if supplemental_data["attributes"] or supplemental_data["associations"]:
                self.output_json["data"]["supplemental_attribute_manager"] = {
                    "attributes": supplemental_data["attributes"],
                    "associations": supplemental_data["associations"],
                }

            self.output_json["data"]["subsystems"] = {}
            self.output_json["data"]["masked_components"] = {}
            self.output_json["data"].setdefault(
                "internal", {"uuid": {"value": str(uuid4())}, "ext": {}, "units_info": None}
            )

            non_finite = find_non_finite_values(self.output_json)
            if non_finite:
                shown = ", ".join(non_finite[:10])
                raise ValueError(f"Cannot export {len(non_finite)} non-finite value(s) to PSY JSON: {shown}")

            logger.debug("Writing JSON output to {}", self.output_path)
            t_write = time.perf_counter()
            dumped_data = orjson.dumps(self.output_json)
            output_size_mb = len(dumped_data) / (1024 * 1024)
            with open(self.output_path, "wb") as f:
                f.write(dumped_data)
            logger.debug("JSON written in {:.2f}s ({:.1f} MB)", time.perf_counter() - t_write, output_size_mb)

            if self.should_export_time_series:
                self._export_time_series()

            time_series_file = self.output_json["data"].get("time_series_storage_file")
            logger.success(
                "System exported successfully to {} in {:.2f}s ({} components{})",
                self.output_path.resolve(),
                time.perf_counter() - t0,
                len(components),
                f"; time series: {(self.output_path.parent / time_series_file).resolve()}"
                if time_series_file
                else "",
            )
            return Ok(None)
        except Exception as e:  # noqa: BLE001
            logger.error("Failed to export system: {}", e)
            return Err(f"Export failed: {e}")

    def _export_time_series(self) -> None:
        """Export time series data to HDF5 format."""
        try:
            logger.debug("Converting time series storage to HDF5")
            t0 = time.perf_counter()
            time_series_manager = self.system._time_series_mgr
            for reservoir in self.system.get_components(HydroReservoir):
                set_time_series_scaling_factor_multiplier(
                    self.system,
                    reservoir,
                    "inflow",
                    "get_inflow",
                )
            h5_storage = time_series_manager.convert_storage(
                in_place=False,
                time_series_storage_type=TimeSeriesStorageType.HDF5,
            )
            self._copy_deterministic_time_series(time_series_manager, h5_storage)
            time_series_manager._storage = h5_storage

            storage_file_path = f"{self.output_path.stem}_time_series_storage.h5"
            full_storage_path = self.output_path.parent / storage_file_path

            import os

            if os.path.exists(full_storage_path):
                os.remove(full_storage_path)
                logger.debug("Removed existing HDF5 storage: {}", full_storage_path)

            logger.debug("Serializing time series to {}", full_storage_path)
            self.system._time_series_mgr.serialize({}, full_storage_path, db_name=self.system.DB_FILENAME)

            # Inject compression metadata attributes expected by InfrastructureSystems.jl
            self._patch_compression_attributes(full_storage_path)
            self._patch_time_series_data_attributes(full_storage_path)

            # Patch the embedded SQLite metadata to rename legacy component types
            self._patch_time_series_owner_types(full_storage_path)
            # Normalize embedded metadata tables/references so Julia IS migrations can load safely.
            self._normalize_time_series_metadata(full_storage_path)

            self.output_json["data"]["time_series_storage_type"] = (
                "InfrastructureSystems.Hdf5TimeSeriesStorage"
            )
            self.output_json["data"]["time_series_storage_file"] = storage_file_path

            dumped_data = orjson.dumps(self.output_json)
            with open(self.output_path, "wb") as f:
                f.write(dumped_data)

            h5_size_mb = full_storage_path.stat().st_size / (1024 * 1024)
            logger.info(
                "Time series exported to {} ({:.1f} MB) in {:.2f}s",
                storage_file_path,
                h5_size_mb,
                time.perf_counter() - t0,
            )
        except Exception as e:
            logger.error("Failed to export time series: {}", e)
            raise

    @staticmethod
    def _copy_deterministic_time_series(time_series_manager: Any, target_storage: Any) -> None:
        """Copy forecast arrays omitted by Infrasys storage conversion.

        Parsed PSY forecasts are relabelled ``DeterministicSingleTimeSeries`` even when their data is
        a windowed forecast with no backing static series, so both labels are copied when missing.
        """
        metadata_store = time_series_manager._metadata_store
        source_storage = time_series_manager._storage
        uuids = dict.fromkeys(
            [
                *metadata_store.unique_uuids_by_type("Deterministic"),
                *metadata_store.unique_uuids_by_type("DeterministicSingleTimeSeries"),
            ]
        )
        with target_storage.open_time_series_store() as target_file:
            stored = set(target_file[target_storage.HDF5_TS_ROOT_PATH])
        for time_series_uuid in uuids:
            if str(time_series_uuid) in stored:
                continue
            metadata = metadata_store.list_metadata_with_time_series_uuid(time_series_uuid, limit=1)
            if len(metadata) != 1:
                raise RuntimeError(
                    f"Expected one metadata row for deterministic time series {time_series_uuid}, "
                    f"got {len(metadata)}"
                )
            metadata_item = metadata[0]
            # The HDF5 export flattens forecasts into the static series backing a
            # DeterministicSingleTimeSeries, which only preserves non-overlapping windows.
            if metadata_item.window_count > 1 and metadata_item.interval != metadata_item.horizon:
                raise RuntimeError(
                    f"Cannot export forecast '{metadata_item.name}' ({time_series_uuid}) with overlapping "
                    f"windows (horizon={metadata_item.horizon}, interval={metadata_item.interval})"
                )
            source_time_series = source_storage.get_time_series(metadata_item)
            target_storage.add_time_series(
                metadata_item,
                Deterministic.from_array(
                    data=np.asarray(source_time_series.data_array, dtype=float),
                    name=metadata_item.name,
                    initial_timestamp=metadata_item.initial_timestamp,
                    resolution=metadata_item.resolution,
                    horizon=metadata_item.horizon,
                    interval=metadata_item.interval,
                    window_count=metadata_item.window_count,
                ),
            )

    def _patch_compression_attributes(self, h5_path: Path) -> None:
        """Write compression-settings attributes to the ``time_series`` group.

        InfrastructureSystems.jl reads these five attributes from the group in
        ``_deserialize_compression_settings!``.  The Python infrasys library does not
        write them, so they must be injected after serialization.
        """
        import h5py
        import numpy as np

        TS_GROUP = "time_series"
        ATTRS: dict[str, object] = {
            "compression_enabled": np.uint8(0),
            "compression_level": np.int64(3),
            "compression_shuffle": np.uint8(1),
            "compression_type": np.bytes_(b"DEFLATE"),
            "data_format_version": np.bytes_(b"2.0.0"),
        }

        with h5py.File(h5_path, "a") as h5f:
            if TS_GROUP not in h5f:
                logger.warning("HDF5 file has no '{}' group; skipping compression attribute patch", TS_GROUP)
                return
            grp = h5f[TS_GROUP]
            for key, value in ATTRS.items():
                if key not in grp.attrs:
                    grp.attrs[key] = value
        logger.debug("Patched compression attributes on '{}'", TS_GROUP)

    @staticmethod
    def _patch_time_series_data_attributes(h5_path: Path) -> None:
        """Make HDF5 groups compatible with InfrastructureSystems.jl readers."""
        import h5py
        import numpy as np

        with h5py.File(h5_path, "a") as h5_file:
            time_series_group = h5_file.get("time_series")
            if time_series_group is None:
                return
            patched = 0
            for series_group in time_series_group.values():
                if not isinstance(series_group, h5py.Group) or "data" not in series_group:
                    continue
                series_type = series_group.attrs.get("type")
                if isinstance(series_type, bytes):
                    series_type = series_type.decode()
                if series_type == "Deterministic":
                    data = np.asarray(series_group["data"][:])
                    if data.ndim != 1:
                        flattened = data.reshape(-1)
                        del series_group["data"]
                        series_group.create_dataset("data", data=flattened, compression=5)
                    # Julia's DeterministicSingleTimeSeries wraps a static series.
                    series_group.attrs["type"] = "SingleTimeSeries"
                    patched += 1
                if "module" not in series_group.attrs:
                    series_group.attrs["module"] = "InfrastructureSystems"
                    patched += 1
                if "data_type" not in series_group.attrs:
                    series_group.attrs["data_type"] = "Float64"
                    patched += 1
        logger.debug("Patched {} time series HDF5 attributes", patched)

    def _patch_time_series_owner_types(self, h5_path: Path) -> None:
        """Post-process the HDF5 to rename legacy owner_type values in the embedded SQLite metadata."""
        import sqlite3
        import tempfile

        import h5py
        import numpy as np

        H5_METADATA_KEY = "time_series_metadata"
        TYPE_RENAMES = {"HydroEnergyReservoir": "HydroReservoir"}

        with h5py.File(h5_path, "r") as h5f:
            if H5_METADATA_KEY not in h5f:
                return
            ts_meta_bytes = bytes(h5f[H5_METADATA_KEY][:])

        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(ts_meta_bytes)

        try:
            con = sqlite3.connect(tmp_path)
            total_updated = sum(
                con.execute(
                    "UPDATE time_series_associations SET owner_type = ? WHERE owner_type = ?",
                    (new, old),
                ).rowcount
                for old, new in TYPE_RENAMES.items()
            )
            con.commit()
            con.close()

            if total_updated > 0:
                with h5py.File(h5_path, "a") as h5f:
                    del h5f[H5_METADATA_KEY]
                    h5f.create_dataset(
                        H5_METADATA_KEY, data=np.frombuffer(tmp_path.read_bytes(), dtype=np.uint8)
                    )
                logger.debug(
                    "Patched {} time series owner_type entries (HydroEnergyReservoir → HydroReservoir)",
                    total_updated,
                )
        finally:
            tmp_path.unlink(missing_ok=True)

    def _normalize_time_series_metadata(self, h5_path: Path) -> None:
        """Run metadata schema/reference normalization on embedded SQLite metadata."""
        from r2x_sienna.upgrader.data_upgrader import _upgrade_h5_time_series_metadata

        result = _upgrade_h5_time_series_metadata(h5_path, normalize_resolutions=True)
        if result.is_err():
            msg = str(result.err())
            raise RuntimeError(msg)


def to_psy(
    config: Any,
    system: Any,
    system_data: dict,
    filename: str,
    /,
    *,
    write_year: int | None = None,
    **kwargs: Any,
) -> Result[None, str]:
    """Legacy function for exporting to Sienna PSY format.

    Note: This function is provided for backwards compatibility.
    New code should use SiennaExporter directly via Plugin.from_context().
    """
    from r2x_core import DataStore, PluginContext

    # Create exporter config with required output_path
    exporter_config = SiennaExporterConfig(
        output_path=str(filename),
        system_base_power=getattr(config, "system_base_power", 100.0),
        scenario=getattr(config, "scenario", "base"),
    )

    store = DataStore(path=Path(filename).parent)
    ctx: PluginContext[SiennaExporterConfig] = PluginContext(
        config=exporter_config, system=system, store=store
    )
    exporter = SiennaExporter()
    exporter.ctx = ctx
    exporter.system_data = system_data

    result = exporter.on_validate()
    if result.is_err():
        raise RuntimeError(f"Validation failed: {result.err()}")

    result = exporter.on_export()
    if result.is_err():
        raise RuntimeError(f"Export failed: {result.err()}")
    return result
