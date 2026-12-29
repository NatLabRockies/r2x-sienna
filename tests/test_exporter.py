import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import h5py
import numpy as np
import pytest
from infrasys import Deterministic, SingleTimeSeries, System, TimeSeriesStorageType
from r2x_core import DataStore, PluginContext
from rust_ok import Err, Ok

import r2x_sienna.exporter as exporter_mod
from r2x_sienna import (
    SiennaConfig,
    SiennaExporter,
    SiennaParser,
)
from r2x_sienna.models import (
    ACBus,
    Arc,
    Complex,
    HydroReservoir,
    MinMax,
    PhaseShiftingTransformer,
    PhaseShiftingTransformer3W,
    PowerLoad,
    PrimeMoversType,
    RenewableDispatch,
    StorageCost,
    SynchronousCondenser,
    TapTransformer,
    ThermalFuels,
    ThermalGenerationCost,
    ThermalMultiStart,
    ThermalStandard,
    Transformer2W,
    Transformer3W,
)
from r2x_sienna.serialization import serialize_component_to_psy, serialize_value
from r2x_sienna.units import ActivePower, ApparentPower, ReactivePower


@pytest.mark.parametrize(
    ("power_unit", "power_value", "reactive_unit", "reactive_value", "base_unit", "base_value"),
    [
        ("MW", 20.0, "MVAr", 10.0, "MVA", 40.0),
        ("kW", 20_000.0, "kVAr", 10_000.0, "kVA", 40_000.0),
        ("kW", 20_000.0, "var", 10_000_000.0, "VA", 40_000_000.0),
        (None, 20.0, None, 10.0, None, 40.0),
    ],
)
@pytest.mark.parametrize("skip_validation", [False, True])
def test_power_load_serialization_uses_device_base(
    tmp_path, power_unit, power_value, reactive_unit, reactive_value, base_unit, base_value, skip_validation
):
    load = PowerLoad(
        name="load",
        bus=ACBus.example(),
        active_power=ActivePower(power_value, power_unit) if power_unit is not None else power_value,
        reactive_power=ReactivePower(reactive_value, reactive_unit)
        if reactive_unit is not None
        else reactive_value,
        max_active_power=ActivePower(power_value * 1.5, power_unit)
        if power_unit is not None
        else power_value * 1.5,
        max_reactive_power=ReactivePower(reactive_value * 1.2, reactive_unit)
        if reactive_unit is not None
        else reactive_value * 1.2,
        base_power=ApparentPower(base_value, base_unit) if base_unit is not None else base_value,
    )

    system = System(name="load", auto_add_composed_components=True)
    system.add_component(load)
    system.add_time_series(
        SingleTimeSeries.from_array(
            data=[0.25, 0.5],
            name="max_active_power",
            initial_timestamp=datetime(2023, 1, 1, tzinfo=UTC),
            resolution=timedelta(hours=1),
        ),
        load,
    )
    exporter_mod.set_time_series_scaling_factor_multiplier(
        system, load, "max_active_power", "get_max_active_power"
    )
    output = tmp_path / "load.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=system)
    )

    assert exporter.on_export().is_ok()
    components = json.loads(output.read_text())["data"]["components"]
    data = next(item for item in components if item.get("name") == "load")

    assert data["active_power"] == pytest.approx(0.5)
    assert data["reactive_power"] == pytest.approx(0.25)
    assert data["max_active_power"] == pytest.approx(0.75)
    assert data["max_reactive_power"] == pytest.approx(0.3)
    assert data["base_power"] == pytest.approx(40.0)

    parser = SiennaParser.from_context(
        PluginContext(
            config=SiennaConfig(json_path=str(output), model_year=2023, skip_validation=skip_validation),
            store=DataStore(path=tmp_path),
        )
    )
    restored = parser.run().system.get_component(PowerLoad, "load")
    assert restored.active_power.to("MW").magnitude == pytest.approx(20.0)
    assert restored.base_power.to("MVA").magnitude == pytest.approx(40.0)
    assert isinstance(restored.reactive_power, ReactivePower)
    assert restored.reactive_power.to("MVAr").magnitude == pytest.approx(10.0)
    assert restored.max_active_power.to("MW").magnitude == pytest.approx(30.0)
    assert isinstance(restored.max_reactive_power, ReactivePower)
    assert restored.max_reactive_power.to("MVAr").magnitude == pytest.approx(12.0)
    assert parser.system.get_time_series(restored, "max_active_power").data.tolist() == pytest.approx(
        [0.25, 0.5]
    )


def test_storage_cost_omits_null_variable_curves():
    serialized = serialize_value(StorageCost(charge_variable_cost=None, discharge_variable_cost=None))

    assert "charge_variable_cost" not in serialized
    assert "discharge_variable_cost" not in serialized


def test_export_maps_infinite_defaults_to_psy_sentinels():
    """orjson writes inf as null, so infinite defaults must use PowerSystems.jl sentinels."""
    from r2x_sienna.models import Source, ThermalMultiStart

    thermal = serialize_component_to_psy(ThermalMultiStart.example())
    source = serialize_component_to_psy(Source.example())

    assert thermal["time_at_status"] == 1e4
    assert source["operation_cost"]["energy_import_weekly_limit"] == 1e6
    assert source["operation_cost"]["energy_export_weekly_limit"] == 1e6


def test_export_rejects_other_non_finite_values(simple_test_system, tmp_path):
    """Other non-finite values would silently become null in the PSY JSON."""
    generator = next(iter(simple_test_system.get_components(ThermalStandard)))
    generator.active_power = float("nan")
    output = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=simple_test_system)
    )
    exporter.should_export_time_series = False

    result = exporter.on_export()

    assert result.is_err()
    assert "active_power" in str(result.err())
    assert not output.exists()


def _export_with_logs(system, output):
    from loguru import logger

    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=system)
    )
    exporter.should_export_time_series = False
    logger.enable("r2x_sienna")
    try:
        assert exporter.on_export().is_ok()
    finally:
        logger.disable("r2x_sienna")
    return {item["name"]: item for item in json.loads(output.read_text())["data"]["components"]}


def test_export_fills_safe_defaults_for_psy_required_fields(tmp_path, caplog):
    """Gaps with a principled value are filled so the component loads in PowerSystems.jl."""
    from r2x_core import System as R2XSystem

    from r2x_sienna.models import Line, MonitoredLine

    bus_a = ACBus(name="a", number=1, base_voltage=230.0, angle=0.0, magnitude=1.0)
    bus_b = ACBus(name="b", number=2, base_voltage=230.0, angle=0.0, magnitude=1.0)
    arc = Arc(from_to=bus_a, to_from=bus_b)
    load = PowerLoad(name="load", bus=bus_a, active_power=1.0)
    transformer = Transformer2W(name="transformer", arc=arc, r=0.01, x=0.05, rating=1.0)
    line = Line.example().model_copy(update={"name": "line", "arc": arc, "b": None})
    monitored = MonitoredLine.example().model_copy(
        update={"name": "monitored", "arc": arc, "flow_limits": None}
    )
    system = R2XSystem(name="incomplete", system_base=100.0)
    system.add_components(bus_a, bus_b, arc, load, transformer, line, monitored)

    exported = _export_with_logs(system, tmp_path / "system.json")

    assert {k: exported["load"][k] for k in ("reactive_power", "max_reactive_power", "base_power")} == {
        "reactive_power": 0.0,
        "max_reactive_power": 0.0,
        "base_power": 100.0,
    }
    assert exported["load"]["max_active_power"] == exported["load"]["active_power"]
    assert exported["transformer"]["base_power"] == 100.0
    assert exported["transformer"]["primary_shunt"] == {"real": 0.0, "imag": 0.0}
    assert exported["line"]["b"] == {"from": 0.0, "to": 0.0}
    assert exported["monitored"]["flow_limits"] == {"from_to": 100.0, "to_from": 100.0}
    assert "PowerLoad 'load' (reactive_power=0.0" in caplog.text
    assert "lack fields PowerSystems.jl requires" not in caplog.text


def test_export_warns_for_psy_required_fields_without_safe_default(tmp_path, caplog):
    """Fields with no correct default are written unset and reported."""
    from r2x_core import System as R2XSystem

    generator = ThermalStandard.example().model_copy(update={"name": "unplaced", "bus": None})
    system = R2XSystem(name="incomplete", system_base=100.0)
    system.add_component(generator)

    exported = _export_with_logs(system, tmp_path / "system.json")

    assert exported["unplaced"]["bus"] is None
    assert "ThermalStandard 'unplaced' (bus)" in caplog.text


def test_model_examples_serialize_all_psy_required_fields():
    """Every example must produce a component PowerSystems.jl can construct."""
    import inspect

    from r2x_sienna import models
    from r2x_sienna.serialization import PSY_REQUIRED_FIELDS, missing_psy_required_fields

    checked = []
    for name in PSY_REQUIRED_FIELDS:
        cls = getattr(models, name, None)
        if inspect.isclass(cls) and "example" in vars(cls):
            assert missing_psy_required_fields(serialize_component_to_psy(cls.example())) == [], name
            checked.append(name)
    assert len(checked) >= 15


def test_cost_serialization_includes_default_fields():
    """PowerSystems.jl cost constructors require fields Python fills with defaults."""
    from infrasys.cost_curves import CostCurve, FuelCurve, UnitSystem
    from infrasys.value_curves import LinearCurve

    from r2x_sienna.models import ThermalGenerationCost
    from r2x_sienna.models.costs import RenewableGenerationCost

    thermal = serialize_value(
        ThermalGenerationCost(
            variable=FuelCurve(value_curve=LinearCurve(10), power_units=UnitSystem.NATURAL_UNITS)
        )
    )
    renewable = serialize_value(
        RenewableGenerationCost(
            variable=CostCurve(value_curve=LinearCurve(1.0), power_units=UnitSystem.NATURAL_UNITS)
        )
    )

    assert {"fixed", "start_up", "shut_down", "variable"} <= thermal.keys()
    assert thermal["variable"]["fuel_cost"] == 0.0
    assert {"fixed", "variable"} <= renewable.keys()
    assert "curtailment_cost" not in renewable


@pytest.mark.parametrize(
    ("component", "fields"),
    [
        ("line", ("g",)),
        ("monitored_line", ("g",)),
        (
            "vsc",
            (
                "max_dc_current_from",
                "max_dc_current_to",
                "rating_from",
                "rating_to",
                "voltage_limits_from",
                "voltage_limits_to",
            ),
        ),
    ],
)
def test_export_omits_unset_fields_with_psy_defaults(component, fields):
    """Unset fields that PowerSystems.jl declares non-nullable must use its constructor defaults."""
    from r2x_sienna.models import Line, MonitoredLine, TwoTerminalVSCLine

    model = {"line": Line, "monitored_line": MonitoredLine, "vsc": TwoTerminalVSCLine}[component].example()
    for field in fields:
        setattr(model, field, None)

    serialized = serialize_component_to_psy(model)

    assert all(field not in serialized for field in fields)


@pytest.mark.parametrize(
    "transformer_type",
    [Transformer2W, TapTransformer, PhaseShiftingTransformer, Transformer3W, PhaseShiftingTransformer3W],
)
def test_transformer_export_omits_missing_base_voltages(transformer_type):
    """Missing voltages must be absent, not null, for PSY constructor defaults to apply."""
    transformer = transformer_type.example()
    fields = ["base_voltage_primary", "base_voltage_secondary"]
    if isinstance(transformer, (Transformer3W, PhaseShiftingTransformer3W)):
        fields.append("base_voltage_tertiary")
    for field in fields:
        setattr(transformer, field, None)

    serialized = serialize_component_to_psy(transformer)

    assert all(field not in serialized for field in fields)
    assert all(getattr(transformer, field) is None for field in fields)


def test_transformer_export_preserves_positive_and_omits_zero_base_voltages():
    """A 0 kV base is never usable by PowerSystems.jl, so export lets it fall back to the bus."""
    transformer = Transformer3W.example()
    transformer.base_voltage_primary = 120.0
    transformer.base_voltage_secondary = 0.0
    transformer.base_voltage_tertiary = None

    serialized = serialize_component_to_psy(transformer)

    assert serialized["base_voltage_primary"] == 120.0
    assert "base_voltage_secondary" not in serialized
    assert "base_voltage_tertiary" not in serialized
    assert transformer.base_voltage_secondary == 0.0


@pytest.mark.parametrize("transformer_type", [Transformer3W, PhaseShiftingTransformer3W])
def test_three_winding_export_omits_unset_winding_ratings(transformer_type):
    """PowerSystems.jl requires Float64 winding ratings, so unset values must use its 0.0 default."""
    transformer = transformer_type.example()
    transformer.rating_primary = 50.0
    transformer.rating_secondary = None
    transformer.rating_tertiary = None

    serialized = serialize_component_to_psy(transformer)

    assert serialized["rating_primary"] == 50.0
    assert "rating_secondary" not in serialized
    assert "rating_tertiary" not in serialized


def test_three_winding_transformer_with_null_bus_angles_roundtrips(tmp_path):
    """Null angles and unset winding fields must survive export and re-parsing."""
    from r2x_core import System as R2XSystem

    transformer = Transformer3W.example()
    system = R2XSystem(name="transformer-3w", system_base=100.0, auto_add_composed_components=True)
    system.add_component(transformer)
    output_file = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output_file)), system=system)
    )
    exporter.should_export_time_series = False
    exporter.run()

    parser = SiennaParser.from_context(
        PluginContext(
            config=SiennaConfig(json_path=str(output_file), model_year=2029),
            store=DataStore(path=tmp_path),
        )
    )
    parsed_system = parser.run().system
    parsed = parsed_system.get_component(Transformer3W, transformer.name)

    assert all(bus.angle is None for bus in parsed_system.get_components(ACBus))
    assert parsed.base_voltage_primary == transformer.base_voltage_primary
    assert parsed.rating_primary is None


def test_transformer_base_voltages_roundtrip(tmp_path):
    """Unspecified bases are recovered from the connected buses when parsing the PSY export."""
    from r2x_core import System as R2XSystem

    primary = ACBus(name="primary", number=1, base_voltage=230.0, angle=0.0, magnitude=1.0)
    secondary = ACBus(name="secondary", number=2, base_voltage=115.0, angle=0.0, magnitude=1.0)
    arc = Arc(from_to=primary, to_from=secondary)
    transformer = Transformer2W(
        name="transformer",
        arc=arc,
        r=0.01,
        x=0.05,
        primary_shunt=Complex(real=0.0, imag=0.0),
        rating=1.0,
        base_power=100.0,
    )
    system = R2XSystem(name="transformer-roundtrip", system_base=100.0)
    system.add_components(primary, secondary, arc, transformer)
    output_file = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output_file)), system=system)
    )
    exporter.should_export_time_series = False
    exporter.run()

    output = json.loads(output_file.read_text())
    exported = next(c for c in output["data"]["components"] if c.get("name") == transformer.name)
    assert "base_voltage_primary" not in exported
    assert "base_voltage_secondary" not in exported

    parser = SiennaParser.from_context(
        PluginContext(
            config=SiennaConfig(json_path=str(output_file), model_year=2029),
            store=DataStore(path=tmp_path),
        )
    )
    parsed = parser.run().system.get_component(Transformer2W, transformer.name)
    assert parsed.base_voltage_primary == 230.0
    assert parsed.base_voltage_secondary == 115.0
    assert parsed.r == transformer.r
    assert parsed.x == transformer.x


def test_thermal_trajectory_exports_without_unit_envelope():
    """Structured unit fields without a custom serializer still use the PSY shape."""
    thermal = ThermalMultiStart.example()
    serialized = serialize_component_to_psy(thermal)

    assert serialized["power_trajectory"] == {"startup": 0.5, "shutdown": 0.25}


def test_unvalidated_limits_export_without_unit_envelope():
    """Components parsed without validation retain plain PSY limits on export."""
    limits = {"min": -1.0, "max": 1.0}
    condenser = SynchronousCondenser.model_construct(
        name="unvalidated-condenser",
        base_power=100.0,
        reactive_power=0.0,
        rating=1.0,
        reactive_power_limits=limits,
    )
    with pytest.warns(UserWarning, match="Pydantic serializer warnings"):
        serialized = serialize_component_to_psy(condenser)

    assert serialized["reactive_power_limits"] == limits


@pytest.mark.parametrize("base_power", [0.0, 100.0])
@pytest.mark.parametrize("unit_envelope", [False, True])
def test_structured_unit_limits_roundtrip(base_power, unit_envelope, tmp_path):
    """PSY limits retain their per-unit values and parsed components bind their system base."""
    from r2x_core import System as R2XSystem

    bus = ACBus(name="condenser-bus", number=1, base_voltage=230.0, angle=0.0, magnitude=1.0)
    condenser = SynchronousCondenser(
        name="condenser",
        bus=bus,
        base_power=base_power,
        reactive_power=0.0,
        rating=1.0,
        reactive_power_limits=MinMax(min=-base_power, max=base_power),
    )
    system = R2XSystem(name="unit-roundtrip", system_base=200.0)
    system.add_components(bus, condenser)
    output_file = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(
            config=SiennaConfig(output_path=str(output_file), system_base_power=200.0),
            system=system,
            store=DataStore(path=tmp_path),
        )
    )
    exporter.should_export_time_series = False
    exporter.run()

    serialized = json.loads(output_file.read_text())
    condenser_data = next(c for c in serialized["data"]["components"] if c["name"] == condenser.name)
    expected_limits = {"min": 0.0, "max": 0.0} if base_power == 0.0 else {"min": -1.0, "max": 1.0}
    assert condenser_data["reactive_power_limits"] == expected_limits
    if unit_envelope:
        condenser_data["reactive_power_limits"] = {"value": expected_limits, "unit": "pu"}
        output_file.write_text(json.dumps(serialized))

    parser = SiennaParser.from_context(
        PluginContext(
            config=SiennaConfig(json_path=str(output_file), system_base_power=200.0, model_year=2029),
            store=DataStore(path=tmp_path),
        )
    )
    parsed_system = parser.run().system
    parsed = parsed_system.get_component(SynchronousCondenser, condenser.name)
    assert parsed.reactive_power_limits == condenser.reactive_power_limits
    assert parsed.base_power == base_power
    assert parsed.system_base == 200.0
    assert parsed.bus is parsed_system.get_component(ACBus, bus.name)
    assert parsed.bus.system_base == 200.0


@pytest.fixture
def data_store():
    """Create a DataStore instance for tests."""
    return DataStore()


def test_exporter_copies_deterministic_data_to_hdf5(tmp_path: Path):
    system = System(name="deterministic-export")
    reservoir = HydroReservoir.example()
    system.add_component(reservoir)
    timestamp = datetime(2023, 1, 1, tzinfo=UTC)
    system.add_time_series(
        SingleTimeSeries.from_array(
            data=[0.0] * 8760,
            name="inflow",
            resolution=timedelta(hours=1),
            initial_timestamp=timestamp,
        ),
        reservoir,
    )
    system.add_time_series(
        Deterministic.from_array(
            data=np.zeros((365, 24)),
            name="inflow",
            resolution=timedelta(hours=1),
            initial_timestamp=timestamp,
            horizon=timedelta(days=1),
            interval=timedelta(days=1),
            window_count=365,
        ),
        reservoir,
    )

    manager = system._time_series_mgr
    target_storage = manager.convert_storage(
        in_place=False,
        time_series_storage_type=TimeSeriesStorageType.HDF5,
    )
    SiennaExporter._copy_deterministic_time_series(manager, target_storage)
    manager._storage = target_storage
    h5_path = tmp_path / "time_series.h5"
    manager.serialize({}, h5_path, db_name=system.DB_FILENAME)
    SiennaExporter._patch_time_series_data_attributes(h5_path)

    with h5py.File(h5_path, "r") as h5_file:
        data_groups = set(h5_file["time_series"])
        for group in h5_file["time_series"].values():
            assert group.attrs["type"] == "SingleTimeSeries"
            assert group.attrs["module"] == "InfrastructureSystems"
            assert group.attrs["data_type"] == "Float64"
            assert group["data"].ndim == 1
    uuids = {
        row[0]
        for row in manager._metadata_store._con.execute(
            "SELECT time_series_uuid FROM time_series_associations"
        )
    }
    assert uuids <= data_groups


def test_export_logs_success_with_output_paths(simple_test_system, tmp_path, caplog):
    """A successful export reports where the system JSON and time series were written."""
    from loguru import logger

    output = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=simple_test_system)
    )
    logger.enable("r2x_sienna")
    try:
        assert exporter.on_export().is_ok()
    finally:
        logger.disable("r2x_sienna")

    assert f"System exported successfully to {output.resolve()}" in caplog.text
    assert f"time series: {(tmp_path / 'system_time_series_storage.h5').resolve()}" in caplog.text


def test_export_without_time_series_writes_system_internal(simple_test_system, tmp_path):
    """PowerSystems.jl requires data.internal even when no time series storage is written."""
    output = tmp_path / "system.json"
    exporter = SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=simple_test_system)
    )
    exporter.should_export_time_series = False
    exporter.run()

    data = json.loads(output.read_text())["data"]
    assert set(data["internal"]) == {"uuid", "ext", "units_info"}
    assert "time_series_storage_file" not in data


def test_exporter_keeps_parsed_forecast_data(tmp_path: Path, data_folder: Path):
    """Forecasts parsed from PSY must keep their data when exported."""
    import shutil

    source = data_folder / "2area-5bus-system"
    work = tmp_path / "input"
    shutil.copytree(source, work)
    parser = SiennaParser.from_context(
        PluginContext(
            config=SiennaConfig(json_path=str(work / "test_system.json"), model_year=2020),
            store=DataStore(path=work),
        )
    )
    system = parser.run().system
    load = next(iter(system.get_components(PowerLoad)))
    expected = np.asarray(system.get_time_series(load, "max_active_power").data_array, dtype=float)

    output = tmp_path / "export" / "system.json"
    output.parent.mkdir()
    SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=system)
    ).run()

    h5_path = output.parent / "system_time_series_storage.h5"
    with h5py.File(h5_path, "r") as h5_file:
        data_groups = set(h5_file["time_series"])
        metadata = bytes(h5_file["time_series_metadata"][:])
    database = tmp_path / "metadata.db"
    database.write_bytes(metadata)
    import sqlite3

    with sqlite3.connect(database) as connection:
        associations = dict(
            connection.execute("SELECT owner_uuid, time_series_uuid FROM time_series_associations").fetchall()
        )
    assert associations
    assert set(associations.values()) <= data_groups
    with h5py.File(h5_path, "r") as h5_file:
        exported = np.asarray(h5_file["time_series"][associations[str(load.uuid)]]["data"][:])
    np.testing.assert_allclose(exported, expected.reshape(-1))


def test_exporter_rejects_overlapping_forecast_windows(tmp_path: Path):
    """Overlapping windows cannot be flattened into a DeterministicSingleTimeSeries."""
    system = System(name="overlapping-forecast")
    reservoir = HydroReservoir.example()
    system.add_component(reservoir)
    system.add_time_series(
        Deterministic.from_array(
            data=np.zeros((3, 24)),
            name="inflow",
            resolution=timedelta(hours=1),
            initial_timestamp=datetime(2023, 1, 1, tzinfo=UTC),
            horizon=timedelta(hours=24),
            interval=timedelta(hours=12),
            window_count=3,
        ),
        reservoir,
    )
    manager = system._time_series_mgr
    target_storage = manager.convert_storage(
        in_place=False, time_series_storage_type=TimeSeriesStorageType.HDF5
    )

    with pytest.raises(RuntimeError, match="overlapping windows"):
        SiennaExporter._copy_deterministic_time_series(manager, target_storage)


@pytest.fixture
def sienna_config_rts(data_folder):
    """Configuration for RTS GMLC test case."""
    return SiennaConfig(
        model_year=2010,
        system_name="RTS GMLC Test System",
        scenario="test_scenario",
        system_base_power=100.0,
        skip_validation=False,
        json_path=str(data_folder / "case_rts_gmlc" / "rts_gmlc_da_sys.json"),
    )


@pytest.fixture
def sienna_config_pjm(data_folder):
    """Configuration for PJM 5-bus test case."""
    return SiennaConfig(
        model_year=2010,
        system_name="PJM 5-Bus Test System",
        scenario="test_scenario",
        system_base_power=100.0,
        skip_validation=False,
        json_path=str(data_folder / "case5_pjm_rt" / "c_sys5_pjm_rt.json"),
    )


@pytest.fixture
def rts_system(sienna_config_rts, data_store):
    """Load RTS GMLC system from test data."""
    ctx = PluginContext(
        config=sienna_config_rts,
        store=data_store,
        skip_validation=sienna_config_rts.skip_validation,
    )
    parser = SiennaParser.from_context(ctx)
    result_ctx = parser.run()
    return result_ctx.system


@pytest.fixture
def pjm_system(sienna_config_pjm, data_store):
    """Load PJM 5-bus system from test data."""
    ctx = PluginContext(
        config=sienna_config_pjm,
        store=data_store,
        skip_validation=sienna_config_pjm.skip_validation,
    )
    parser = SiennaParser.from_context(ctx)
    result_ctx = parser.run()
    return result_ctx.system


@pytest.fixture
def simple_test_system():
    """Create a minimal test system for basic functionality tests."""
    from infrasys import System

    system = System()
    system.name = "simple_test_system"

    bus = ACBus(name="test_bus", number=1)
    system.add_component(bus)

    gen = ThermalStandard(
        name="thermal-standard-test",
        must_run=False,
        bus=bus,
        status=False,
        base_power=100.0,
        rating=200.0,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=MinMax(min=0, max=1),
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=ThermalGenerationCost.example(),
        time_at_status=1_000,
    )
    system.add_component(gen)

    return system


@pytest.fixture
def single_bus_system_with_geoinfo():
    """Create a minimal system with one bus (GeographicInfo SA), one generator (GeometricDistributionForcedOutage SA),
    and one transformer (ImpedanceCorrectionData SA)."""
    from infrasys import System
    from infrasys.base_quantity import ureg

    from r2x_sienna.models import (
        ACBus,
        Arc,
        Area,
        GeographicInfo,
        GeometricDistributionForcedOutage,
        ImpedanceCorrectionData,
        LoadZone,
        Transformer2W,
    )
    from r2x_sienna.models.enums import ACBusTypes
    from r2x_sienna.models.named_tuples import Complex, MinMax

    system = System()
    system.name = "single_bus_geo_system"
    area = Area(name="TestArea")
    load_zone = LoadZone(name="TestLoadZone")
    system.add_component(area)
    system.add_component(load_zone)

    bus = ACBus(
        name="Bus1",
        number=1,
        bustype=ACBusTypes.PQ,
        base_voltage=138 * ureg.kV,
        area=area,
        load_zone=load_zone,
        magnitude=1.0,
        angle=0.0,
        voltage_limits=MinMax(min=0.95, max=1.05),
    )
    system.add_component(bus)

    bus2 = ACBus(
        name="Bus2",
        number=2,
        bustype=ACBusTypes.PQ,
        base_voltage=138 * ureg.kV,
        area=area,
        load_zone=load_zone,
        magnitude=1.0,
        angle=0.0,
        voltage_limits=MinMax(min=0.95, max=1.05),
    )
    system.add_component(bus2)

    geo = GeographicInfo.example()
    geo.geo_json.coordinates = [1.0, 2.0]
    system.add_supplemental_attribute(bus, geo)

    gen = ThermalStandard(
        name="TestGen",
        must_run=False,
        bus=bus,
        status=False,
        base_power=100.0,
        rating=200.0,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=MinMax(min=0, max=1),
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=ThermalGenerationCost.example(),
        time_at_status=1_000,
    )
    system.add_component(gen)

    outage = GeometricDistributionForcedOutage.example()
    system.add_supplemental_attribute(gen, outage)

    arc1 = Arc(from_to=bus, to_from=bus2)
    system.add_component(arc1)
    transformer = Transformer2W(
        name="tr2w-bus1-bus2",
        rating=100,
        arc=arc1,
        active_power_flow=100,
        reactive_power_flow=100,
        primary_shunt=Complex(real=0.0, imag=0.0),
    )
    system.add_component(transformer)

    impedance = ImpedanceCorrectionData.example()
    system.add_supplemental_attribute(transformer, impedance)

    return system, bus.name, [1.0, 2.0], gen.name, outage, transformer.name, impedance


def test_supplemental_attributes_roundtrip(single_bus_system_with_geoinfo, tmp_path):
    """Ensure GeographicInfo, GeometricDistributionForcedOutage, and ImpedanceCorrectionData
    supplemental attributes are preserved after export + parse."""
    from r2x_sienna.models import GeographicInfo, GeometricDistributionForcedOutage, ImpedanceCorrectionData

    system, bus_name, expected_coords, gen_name, expected_outage, transformer_name, expected_impedance = (
        single_bus_system_with_geoinfo
    )

    output_file = tmp_path / "single_bus_geo.json"

    export_cfg = SiennaConfig(
        model_year=2010,
        system_name="single_bus_geo_system",
        scenario="test",
        system_base_power=100.0,
        skip_validation=False,
        output_path=str(output_file),
    )
    export_ctx = PluginContext(config=export_cfg, system=system, store=DataStore(path=tmp_path))
    exporter = SiennaExporter.from_context(export_ctx)
    exporter.should_export_time_series = False
    _ = exporter.run()

    assert output_file.exists()
    assert output_file.stat().st_size > 0

    parse_cfg = SiennaConfig(
        model_year=2010,
        system_name="single_bus_geo_system",
        scenario="test",
        system_base_power=100.0,
        skip_validation=False,
        json_path=str(output_file),
    )
    parse_ctx = PluginContext(config=parse_cfg, store=DataStore(path=tmp_path), skip_validation=False)
    parser = SiennaParser.from_context(parse_ctx)
    parsed_system = parser.run().system

    # Verify Bus GeographicInfo attribute
    parsed_bus = next(
        c
        for c in parsed_system._component_mgr.iter_all()
        if isinstance(c, ACBus) and getattr(c, "name", None) == bus_name
    )
    assert parsed_system.has_supplemental_attribute(parsed_bus)
    assert parsed_system.has_supplemental_attribute(parsed_bus, supplemental_attribute_type=GeographicInfo)
    bus_attrs = parsed_system.get_supplemental_attributes_with_component(parsed_bus)
    assert len(bus_attrs) >= 1
    assert any(a.geo_json.coordinates == expected_coords for a in bus_attrs)

    # Verify Generator GeometricDistributionForcedOutage attribute
    parsed_gen = next(
        c
        for c in parsed_system._component_mgr.iter_all()
        if isinstance(c, ThermalStandard) and getattr(c, "name", None) == gen_name
    )
    assert parsed_system.has_supplemental_attribute(parsed_gen)
    assert parsed_system.has_supplemental_attribute(
        parsed_gen, supplemental_attribute_type=GeometricDistributionForcedOutage
    )
    gen_attrs = parsed_system.get_supplemental_attributes_with_component(parsed_gen)
    outage_attrs = [a for a in gen_attrs if isinstance(a, GeometricDistributionForcedOutage)]
    assert len(outage_attrs) >= 1
    parsed_outage = outage_attrs[0]
    assert parsed_outage.mean_time_to_recovery == expected_outage.mean_time_to_recovery
    assert parsed_outage.outage_transition_probability == expected_outage.outage_transition_probability

    # Verify Transformer ImpedanceCorrectionData attribute
    parsed_transformer = next(
        c
        for c in parsed_system._component_mgr.iter_all()
        if isinstance(c, Transformer2W) and getattr(c, "name", None) == transformer_name
    )
    assert parsed_system.has_supplemental_attribute(parsed_transformer)
    assert parsed_system.has_supplemental_attribute(
        parsed_transformer, supplemental_attribute_type=ImpedanceCorrectionData
    )
    transformer_attrs = parsed_system.get_supplemental_attributes_with_component(parsed_transformer)
    impedance_attrs = [a for a in transformer_attrs if isinstance(a, ImpedanceCorrectionData)]
    assert len(impedance_attrs) >= 1
    parsed_impedance = impedance_attrs[0]
    assert parsed_impedance.table_number == expected_impedance.table_number
    assert parsed_impedance.transformer_winding == expected_impedance.transformer_winding
    assert parsed_impedance.transformer_control_mode == expected_impedance.transformer_control_mode
    assert (
        parsed_impedance.impedance_correction_curve.points
        == expected_impedance.impedance_correction_curve.points
    )


def test_serialize_component_to_psy_rts(rts_system):
    """Test that RTS components can be serialized to PSY format."""
    components = list(rts_system._component_mgr.iter_all())
    assert len(components) > 0, "RTS system should have components"

    component = components[0]
    serialized = serialize_component_to_psy(component)
    assert serialized is not None
    assert "__metadata__" in serialized
    assert "internal" in serialized


def test_serialize_component_to_psy_pjm(pjm_system):
    """Test that PJM components can be serialized to PSY format."""
    components = list(pjm_system._component_mgr.iter_all())
    assert len(components) > 0, "PJM system should have components"

    component = components[0]
    serialized = serialize_component_to_psy(component)
    assert serialized is not None
    assert "__metadata__" in serialized
    assert "internal" in serialized


def test_get_component_output_fields():
    """Test that component output fields can be retrieved."""
    fields = set(ThermalStandard.model_fields.keys())
    assert isinstance(fields, set)
    assert len(fields) > 0


def test_to_psy_serialization_rts(sienna_config_rts, rts_system, tmp_path):
    """Test full PSY serialization with RTS system."""
    output_file = tmp_path / "rts_system.json"

    # Update config with output path
    config = SiennaConfig(**{**sienna_config_rts.model_dump(), "output_path": str(output_file)})

    ctx = PluginContext(config=config, system=rts_system)
    exporter = SiennaExporter.from_context(ctx)
    _ = exporter.run()

    assert output_file.exists()

    with open(output_file, "rb") as f:
        data = json.load(f)

    assert "data" in data
    assert "components" in data["data"]
    assert isinstance(data["data"]["components"], list)
    assert len(data["data"]["components"]) > 0, "Should have serialized components"

    h5_file = output_file.parent / f"{output_file.stem}_time_series_storage.h5"
    if h5_file.exists():
        file_size = h5_file.stat().st_size / (1024 * 1024)
        print(f"Time series data exported to {h5_file} ({file_size:.2f} MB)")


def test_to_psy_serialization_pjm(sienna_config_pjm, pjm_system, tmp_path):
    """Test full PSY serialization with PJM system."""
    output_file = tmp_path / "pjm_system.json"

    # Update config with output path
    config = SiennaConfig(**{**sienna_config_pjm.model_dump(), "output_path": str(output_file)})

    ctx = PluginContext(config=config, system=pjm_system)
    exporter = SiennaExporter.from_context(ctx)
    _ = exporter.run()

    assert output_file.exists()

    with open(output_file, "rb") as f:
        data = json.load(f)

    assert "data" in data
    assert "components" in data["data"]
    assert isinstance(data["data"]["components"], list)
    assert len(data["data"]["components"]) > 0, "Should have serialized components"

    h5_file = output_file.parent / f"{output_file.stem}_time_series_storage.h5"
    if h5_file.exists():
        file_size = h5_file.stat().st_size / (1024 * 1024)
        print(f"Time series data exported to {h5_file} ({file_size:.2f} MB)")


def test_to_psy_serialization_simple(simple_test_system, tmp_path):
    """Test PSY serialization with simple mock system to avoid time series issues."""

    output_file = tmp_path / "simple_system.json"

    config = SiennaConfig(
        model_year=2010,
        system_name="Simple Test System",
        scenario="test",
        system_base_power=100.0,
        skip_validation=False,
        output_path=str(output_file),
    )

    ctx = PluginContext(config=config, system=simple_test_system)
    exporter = SiennaExporter.from_context(ctx)
    exporter.should_export_time_series = False

    # Set system_data for export
    exporter.system_data = {
        "system_information": {
            "internal": {
                "uuid": {"value": "test-uuid"},
                "ext": {},
                "units_info": None,
            },
            "name": "Simple Test System",
            "description": "Simple test system for PSY serialization",
        },
        "data_information": {"version": "1.0", "base_power": 100.0},
    }

    _ = exporter.run()

    assert output_file.exists()

    with open(output_file, "rb") as f:
        data = json.load(f)

    assert "data" in data
    assert "components" in data["data"]
    assert isinstance(data["data"]["components"], list)


def test_set_time_series_scaling_factor_multiplier(infrasys_test_system):
    """Test assigning a PowerSystems scaling function to an existing time series."""
    solar = infrasys_test_system.get_component(RenewableDispatch, "PVBus5")
    load = next(iter(infrasys_test_system.get_components(PowerLoad)))
    connection = infrasys_test_system._time_series_mgr._metadata_store._con

    exporter_mod.set_time_series_scaling_factor_multiplier(
        infrasys_test_system,
        solar,
        "max_active_power",
        "get_max_active_power",
    )

    solar_scaling = connection.execute(
        """
        SELECT scaling_factor_multiplier
        FROM time_series_associations
        WHERE owner_uuid = ? AND name = 'max_active_power'
        """,
        (str(solar.uuid),),
    ).fetchone()[0]
    load_scaling = connection.execute(
        """
        SELECT scaling_factor_multiplier
        FROM time_series_associations
        WHERE owner_uuid = ? AND name = 'max_active_power'
        """,
        (str(load.uuid),),
    ).fetchone()[0]

    expected = {"__metadata__": {"module": "PowerSystems", "function": "get_max_active_power"}}
    assert json.loads(solar_scaling) == expected
    assert load_scaling is None


def test_export_assigns_inflow_scaling_factor_multiplier(tmp_path):
    """Exported HydroReservoir inflow series use the PowerSystems getter."""
    system = System(name="hydro-inflow-scaling")
    reservoir = HydroReservoir.example()
    system.add_component(reservoir)
    system.add_time_series(
        SingleTimeSeries.from_array(
            data=[0.0] * 8760,
            name="inflow",
            resolution=timedelta(hours=1),
            initial_timestamp=datetime(2029, 1, 1, tzinfo=UTC),
        ),
        reservoir,
    )
    system.add_time_series(
        Deterministic.from_array(
            data=np.zeros((365, 24)),
            name="inflow",
            resolution=timedelta(hours=1),
            initial_timestamp=datetime(2029, 1, 1, tzinfo=UTC),
            horizon=timedelta(days=1),
            interval=timedelta(days=1),
            window_count=365,
        ),
        reservoir,
    )

    output_file = tmp_path / "hydro.json"
    config = SiennaConfig(
        model_year=2029,
        system_name="hydro-inflow-scaling",
        scenario="test",
        output_path=str(output_file),
    )
    SiennaExporter.from_context(PluginContext(config=config, system=system)).run()

    assert output_file.exists()
    connection = system._time_series_mgr._metadata_store._con
    scaling_rows = connection.execute(
        """
        SELECT time_series_type, scaling_factor_multiplier
        FROM time_series_associations
        WHERE owner_uuid = ? AND name = 'inflow'
        ORDER BY time_series_type
        """,
        (str(reservoir.uuid),),
    ).fetchall()
    expected = {"__metadata__": {"module": "PowerSystems", "function": "get_inflow"}}
    assert {row[0] for row in scaling_rows} == {
        "Deterministic",
        "SingleTimeSeries",
    }
    assert all(json.loads(row[1]) == expected for row in scaling_rows)


def test_export_normalizes_mixed_time_series_resolutions(tmp_path):
    import sqlite3

    system = System(name="mixed-resolutions")
    for index, resolution in enumerate((timedelta(hours=1), timedelta(hours=1), timedelta(minutes=15))):
        reservoir = HydroReservoir.example().model_copy(update={"name": f"reservoir-{index}"})
        system.add_component(reservoir)
        system.add_time_series(
            SingleTimeSeries.from_array(
                data=[float(index)] * 4,
                name="inflow",
                resolution=resolution,
                initial_timestamp=datetime(2029, 1, 1),
            ),
            reservoir,
        )
    connection = system._time_series_mgr._metadata_store._con
    connection.execute(
        "UPDATE time_series_associations SET resolution = 'P0DT3600.000S' WHERE owner_uuid = ?",
        (str(next(iter(system.get_components(HydroReservoir))).uuid),),
    )
    connection.commit()

    output = tmp_path / "system.json"
    SiennaExporter.from_context(
        PluginContext(config=SiennaConfig(output_path=str(output)), system=system)
    ).run()

    with h5py.File(tmp_path / "system_time_series_storage.h5", "r") as h5_file:
        metadata = h5_file["time_series_metadata"][:].tobytes()
        with sqlite3.connect(":memory:") as exported:
            exported.deserialize(metadata)
            rows = exported.execute(
                "SELECT resolution, COUNT(*) FROM time_series_associations GROUP BY resolution ORDER BY resolution"
            ).fetchall()
            series_ids = [
                row[0] for row in exported.execute("SELECT time_series_uuid FROM time_series_associations")
            ]
        assert rows == [("P0DT3600.000S", 2), ("P0DT900.000S", 1)]
        assert sorted(float(h5_file["time_series"][series_id]["data"][0]) for series_id in series_ids) == [
            0.0,
            1.0,
            2.0,
        ]
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM time_series_associations WHERE resolution = 'P0DT1H'"
        ).fetchone()[0]
        == 1
    )


def test_export_preserves_missing_time_series_scaling_factor(infrasys_test_system, tmp_path):
    """Test that export does not assign a scaling function to raw load time series."""
    load = next(iter(infrasys_test_system.get_components(PowerLoad)))
    output_file = tmp_path / "system.json"
    config = SiennaConfig(
        model_year=2010,
        system_name="Test System",
        scenario="test",
        system_base_power=100.0,
        output_path=str(output_file),
    )

    SiennaExporter.from_context(PluginContext(config=config, system=infrasys_test_system)).run()

    connection = infrasys_test_system._time_series_mgr._metadata_store._con
    scaling = connection.execute(
        """
        SELECT scaling_factor_multiplier
        FROM time_series_associations
        WHERE owner_uuid = ? AND name = 'max_active_power'
        """,
        (str(load.uuid),),
    ).fetchone()[0]
    assert scaling is None


def test_set_time_series_scaling_factor_multiplier_requires_function(simple_test_system):
    """Test rejecting an empty PowerSystems scaling function name."""
    generator = simple_test_system.get_component(ThermalStandard, "thermal-standard-test")
    with pytest.raises(ValueError, match="function_name must not be empty"):
        exporter_mod.set_time_series_scaling_factor_multiplier(
            simple_test_system,
            generator,
            "max_active_power",
            "",
        )


def test_set_time_series_scaling_factor_multiplier_requires_series(simple_test_system):
    """Test requiring the selected time series to exist on the component."""
    generator = simple_test_system.get_component(ThermalStandard, "thermal-standard-test")
    with pytest.raises(ValueError, match="No time series named 'max_active_power'"):
        exporter_mod.set_time_series_scaling_factor_multiplier(
            simple_test_system,
            generator,
            "max_active_power",
            "get_max_active_power",
        )


def test_psy_serialization_with_quantity():
    """Test PSY serialization with Quantity objects."""

    component = ThermalStandard(
        name="thermal-standard-test",
        must_run=False,
        bus=ACBus.example(),
        status=False,
        base_power=100.0,
        rating=200.0,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=MinMax(min=0, max=1),
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=ThermalGenerationCost.example(),
        time_at_status=1_000,
    )

    result = serialize_value(component.rating, "rating")
    assert result is not None


def test_psy_serialization_with_minmax():
    """Test PSY serialization with MinMax objects."""
    from r2x_sienna.models import MinMax

    limits = MinMax(min=10.0, max=100.0)
    component = ThermalStandard(
        name="thermal-standard-test",
        must_run=False,
        bus=ACBus.example(),
        status=False,
        base_power=100,
        rating=1,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=limits,
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=ThermalGenerationCost.example(),
        time_at_status=1_000,
    )

    result = serialize_value(component.active_power_limits, "active_power_limits")
    assert result == {"min": 10.0, "max": 100.0}


def test_psy_serialization_with_operational_cost():
    """Test PSY serialization with operational cost objects."""
    from infrasys.cost_curves import FuelCurve, UnitSystem
    from infrasys.value_curves import LinearCurve

    cost = ThermalGenerationCost(
        variable=FuelCurve(
            value_curve=LinearCurve(10.0, 12),
            vom_cost=LinearCurve(10.0),
            fuel_cost=0.05,
            power_units=UnitSystem.NATURAL_UNITS,
        )
    )

    component = ThermalStandard(
        name="test_gen",
        must_run=False,
        bus=ACBus.example(),
        status=False,
        base_power=100,
        rating=1,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=MinMax(min=0, max=1),
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=cost,
        time_at_status=1_000,
    )

    result = serialize_value(component.operation_cost, "operation_cost")
    assert result is not None
    assert isinstance(result, dict)
    assert "__metadata__" in result


def test_psy_serialization_none_value():
    """Test that PSY serialization returns string values as-is."""
    component = ThermalStandard(
        name="test-gen",
        must_run=False,
        bus=ACBus.example(),
        status=False,
        base_power=100,
        rating=1,
        active_power=0.0,
        reactive_power=0.0,
        active_power_limits=MinMax(min=0, max=1),
        prime_mover_type=PrimeMoversType.CC,
        fuel=ThermalFuels.NATURAL_GAS,
        operation_cost=ThermalGenerationCost.example(),
        time_at_status=1_000,
    )

    result = serialize_value(component.name, "name")
    assert result == "test-gen"


def test_system_data_structure():
    """Test that the system data structure is properly formatted."""
    system_data = {
        "system_information": {"name": "Test System", "description": "Test description"},
        "data_information": {"version": "1.0", "base_power": 100.0, "components": []},
    }

    assert "system_information" in system_data
    assert "data_information" in system_data
    assert isinstance(system_data["system_information"], dict)
    assert isinstance(system_data["data_information"], dict)


def test_rts_system_properties(rts_system):
    """Test that RTS system loads correctly and has expected properties."""
    assert rts_system is not None
    assert rts_system.name is not None

    components = list(rts_system._component_mgr.iter_all())
    assert len(components) > 0

    assert hasattr(rts_system, "_time_series_mgr")


def test_pjm_system_properties(pjm_system):
    """Test that PJM system loads correctly and has expected properties."""
    assert pjm_system is not None
    assert pjm_system.name is not None

    components = list(pjm_system._component_mgr.iter_all())
    assert len(components) > 0

    assert hasattr(pjm_system, "_time_series_mgr")


def test_rts_time_series_files_exist(data_folder):
    """Test that RTS time series files exist."""
    rts_path = data_folder / "case_rts_gmlc"
    json_file = rts_path / "rts_gmlc_da_sys.json"
    h5_file = rts_path / "rts_gmlc_da_sys_time_series_storage.h5"

    assert json_file.exists(), f"RTS JSON file not found: {json_file}"
    assert h5_file.exists(), f"RTS H5 file not found: {h5_file}"


def test_pjm_time_series_files_exist(data_folder):
    """Test that PJM time series files exist."""
    pjm_path = data_folder / "case5_pjm_rt"
    json_file = pjm_path / "c_sys5_pjm_rt.json"
    h5_file = pjm_path / "c_sys5_pjm_rt_time_series_storage.h5"

    assert json_file.exists(), f"PJM JSON file not found: {json_file}"
    assert h5_file.exists(), f"PJM H5 file not found: {h5_file}"


def test_iter_supplemental_attributes_fallback_and_empty():
    class WithMethod:
        def iter_supplemental_attributes(self):
            return [1, 2]

    class Empty:
        pass

    assert list(exporter_mod.iter_supplemental_attributes(WithMethod())) == [1, 2]
    assert tuple(exporter_mod.iter_supplemental_attributes(Empty())) == ()


def test_serialize_supplemental_attributes_skips_unsupported_type():
    class UnsupportedAttr:
        def __init__(self):
            self.uuid = uuid4()

    class Component:
        def __init__(self):
            self.uuid = uuid4()

    attr = UnsupportedAttr()
    component = Component()

    class ComponentMgr:
        def iter_all(self):
            return [component]

    class FakeSystem:
        _component_mgr = ComponentMgr()

        @staticmethod
        def iter_supplemental_attributes():
            return [attr]

        @staticmethod
        def has_supplemental_attribute(_component):
            return True

        @staticmethod
        def get_supplemental_attributes_with_component(_component):
            return [attr]

    assert exporter_mod.serialize_single_supplemental_attribute(attr) is None
    result = exporter_mod.serialize_supplemental_attributes(FakeSystem())
    assert result == {"attributes": [], "associations": []}


def test_exporter_on_validate_returns_err_when_mkdir_fails(simple_test_system, tmp_path, monkeypatch):
    cfg = SiennaConfig(output_path=str(tmp_path / "nested" / "out.json"), model_year=2010)
    ctx = PluginContext(config=cfg, system=simple_test_system, store=DataStore(path=tmp_path))
    exporter = SiennaExporter.from_context(ctx)

    def _raise_mkdir(self, parents=False, exist_ok=False):
        raise OSError("mkdir failed")

    monkeypatch.setattr(Path, "mkdir", _raise_mkdir)
    result = exporter.on_validate()
    assert result.is_err()
    assert "Failed to create output directory" in str(result.err())


def test_exporter_on_export_returns_err_when_component_serialization_raises(
    simple_test_system, tmp_path, monkeypatch
):
    cfg = SiennaConfig(output_path=str(tmp_path / "out.json"), model_year=2010)
    ctx = PluginContext(config=cfg, system=simple_test_system, store=DataStore(path=tmp_path))
    exporter = SiennaExporter.from_context(ctx)
    exporter.should_export_time_series = False
    exporter.system_data = {"data_information": {}, "system_information": {}}

    def _boom(_component):
        raise RuntimeError("serialize boom")

    monkeypatch.setattr(exporter_mod, "serialize_component_to_psy", _boom)
    result = exporter.on_export()
    assert result.is_err()
    assert "Export failed" in str(result.err())


def test_normalize_time_series_metadata_raises_on_upgrade_error(simple_test_system, tmp_path, monkeypatch):
    cfg = SiennaConfig(output_path=str(tmp_path / "out.json"), model_year=2010)
    ctx = PluginContext(config=cfg, system=simple_test_system, store=DataStore(path=tmp_path))
    exporter = SiennaExporter.from_context(ctx)

    import r2x_sienna.upgrader.data_upgrader as du

    monkeypatch.setattr(du, "_upgrade_h5_time_series_metadata", lambda _path, **_kwargs: Err("bad metadata"))
    with pytest.raises(RuntimeError, match="bad metadata"):
        exporter._normalize_time_series_metadata(tmp_path / "dummy.h5")


def test_patch_time_series_owner_types_no_metadata_dataset(simple_test_system, tmp_path):
    import h5py

    cfg = SiennaConfig(output_path=str(tmp_path / "out.json"), model_year=2010)
    ctx = PluginContext(config=cfg, system=simple_test_system, store=DataStore(path=tmp_path))
    exporter = SiennaExporter.from_context(ctx)

    h5_path = tmp_path / "no_meta.h5"
    with h5py.File(h5_path, "w") as f:
        f.create_dataset("not_time_series_metadata", data=[1, 2, 3])

    exporter._patch_time_series_owner_types(h5_path)


def test_to_psy_raises_on_validate_and_export_errors(simple_test_system, tmp_path, monkeypatch):
    output_file = tmp_path / "legacy.json"
    config = SimpleNamespace(system_base_power=100.0, scenario="base")
    system_data = {"data_information": {}, "system_information": {}}

    monkeypatch.setattr(SiennaExporter, "on_validate", lambda self: Err("validation failed"))
    with pytest.raises(Exception, match="Validation failed"):
        exporter_mod.to_psy(config, simple_test_system, system_data, str(output_file))

    monkeypatch.setattr(SiennaExporter, "on_validate", lambda self: Ok(None))
    monkeypatch.setattr(SiennaExporter, "on_export", lambda self: Err("export failed"))
    with pytest.raises(Exception, match="Export failed"):
        exporter_mod.to_psy(config, simple_test_system, system_data, str(output_file))
