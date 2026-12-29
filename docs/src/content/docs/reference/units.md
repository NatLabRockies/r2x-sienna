---
title: "Units Reference"
---

[Current source](https://github.com/NatLabRockies/r2x-sienna/blob/main/src/r2x_sienna/units.py) · [Browse release source](/r2x-sienna/reference/versions/)

`r2x-sienna` unit types are defined in `r2x_sienna.units` and built on the shared `pint` registry (`ureg`).

`PowerLoad` active power is represented in MW and reactive power in MVAr in
Python. PowerSystems JSON stores those fields on the load's device base: the
parser multiplies raw per-unit values by `base_power` and the exporter divides
physical values by it. Parsed values remain unit-bearing physical quantities
even when validation is skipped. A missing load base uses the configured
system base. A bare numeric load base is interpreted as MVA; unit-bearing base
values are preserved and converted to MVA for serialization. Time-series
scaling multipliers are separate from these scalar values.

## Available Quantity Types

- `Distance` (base unit: `meter`)
- `Voltage` (`kilovolt`)
- `Current` (`ampere`)
- `Angle` (`degree`)
- `ActivePower` (`megawatt`)
- `ReactivePower` (`megavar`)
- `ApparentPower` (`volt_ampere`)
- `Time` (`minute`)
- `Resistance` (`ohm`)
- `HeatRate` (`Btu/kWh`)
- `FuelPrice` (`usd/Btu`)
- `VOMPrice` (`usd/kWh`)
- `Energy` (`watthour`)
- `Percentage` (`percent`)
- `EmissionRate` (`kg/MWh`)
- `PowerRate` (`MW/min`)
- `Currency` (`usd`)

A custom currency unit is registered:

```python doctest
>>> from r2x_sienna.units import ureg
>>> assert (1 * ureg.usd).magnitude == 1
```

## Utility Helpers

### `get_magnitude(field)`

Returns plain numeric value from either:

- raw number
- `pint.Quantity`

This is used by getters/serializers to support code paths that accept both quantity objects and scalar values.

## Typical Usage in Models/Scripts

```python doctest
>>> from r2x_sienna.units import ureg
>>> from r2x_sienna.models import ACBus
>>> bus = ACBus(name="Bus1", number=1, base_voltage=138 * ureg.kV)
>>> assert bus.base_voltage.to("kilovolt").magnitude == 138
```

## Per-unit Considerations

Model base classes integrate with per-unit support from `r2x-core` mixins.

- System base power (`system_base_power`) influences per-unit conversions.
- Component fields can store physical units while still supporting per-unit workflows.
- Export paths normalize values into PSY-compatible serialized structures.
