# Shutter Planner

A Home Assistant integration that decides, **shutter by shutter**, where your
roller shutters should be, and says why: night, evening light, heat, solar gain,
absence.

> **This version only observes.** It exposes its decisions as sensors and drives
> nothing: compare them first with what you would have done.

## The rules

For each shutter, the first rule that applies wins:

| Reason | Position | When |
|---|---|---|
| Night | closed | before the morning opening, after dusk, after the general closing |
| Evening | your choice | from dusk to the general closing, to let a cat through for instance |
| Away: sun on the window | heat position | in summer, nobody home |
| Away: solar gain | open | in winter, when the sun really shines on the window |
| Away: insulation | closed | in winter, otherwise |
| Kept open | open | an awning is out, for instance |
| Shaded for the summer | heat position | all day, in summer, for the shutters chosen |
| Against the heat | heat position | sun on the window, and the room too warm or a hot day forecast |
| Day | open | the rest of the time |

- **Living rooms** open with the dawn, but not before a given time; **bedrooms**
  at a fixed time.
- A shutter shading against the heat stays so until 1 °C below the threshold,
  even if a cloud goes by.
- In winter the sun is welcome: only a room really too warm is shaded.
- The **season** comes from the day's forecast maximum; it can be forced with the
  *Season choice* selector.

## Installation

Add `https://github.com/Aarklendoia/ha-shutter-planner` to the Home Assistant
Marketplace (*Settings → Marketplace*, from 2026.11) or, before that, to HACS as
a custom repository (category *Integration*). Restart, then add the
**Shutter Planner** integration.

1. **The house**: weather, absence, times and thresholds.
2. **Facades**: their orientation and, if you have one, a light sensor or the
   output of solar panels facing the same way. Without a sensor, the weather's
   cloud coverage tells whether the sun shines.
3. **Shutters**: their facade, their room and the rules that apply to them.

## Entities

- Per shutter: the **position wanted** (in %) and the **reason**.
- For the house: the **season**, the **forecast maximum** and the **season choice**.

## Limitations

- Nothing is driven, and shutters moved by hand are not seen: that is for the
  next version.
- The general closing must happen before midnight.

## Development

```sh
pip install -r requirements_test.txt ruff
ruff check . && ruff format --check .
pytest
```

The rules live in `custom_components/shutter_planner/engine.py`, without any
dependency on Home Assistant.
