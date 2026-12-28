# Shutter Planner

A Home Assistant integration that decides, **shutter by shutter**, where your
roller shutters should be, says why (night, evening light, heat, solar gain,
absence), and moves them.

> **Nothing moves until you turn on *Drive the shutters*.** Until then the
> decisions are only shown as sensors: compare them first with what you would
> have done.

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

## Driving

Once *Drive the shutters* is on, each shutter is sent its position when it is
more than 3 % away from it, never while it moves, one shutter every 2 seconds.
Every move is noted in the logbook with its reason. The decisions are applied
again every 10 minutes, in case a command was lost. A shutter said to be moving
for more than 3 minutes is taken as stopped, and driven again.

**A shutter moved by hand is left as it is.** A position held for 45 seconds,
more than 5 % away from the last one sent, counts as a move by hand:

- in the day, the shutter is left alone for a while (2 hours by default);
- a bedroom closed in the day is left closed longer (4 hours by default), until
  everything closes at the latest;
- before its opening, or after everything closes, it waits for the next opening;
- opened fully (95 % or more) in the morning while still closed for the night, the
  shutter starts its day instead: the day's rules apply to it at once;
- only set ajar then, to let the cat out for instance, it is left so until its
  usual opening, dawn included. Closed again, it goes back to its night.

Everything is released when everything closes. Each shutter also has a
*Keep as is* switch (until everything closes), and *Release all shutters* gives
every shutter back to the plan.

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

- Per shutter: the **position wanted** (in %), the **reason** and **keep as is**.
- For the house: **drive the shutters**, **release all shutters**, the **season**,
  the **forecast maximum** and the **season choice**.

## Card

The integration brings its own dashboard card, in English and French. After
installing or updating, restart Home Assistant and reload the page; then edit any
dashboard, *Add card*, and choose **Shutter Planner**. There is no resource to
add and no entity to list: the card finds the shutters planned.

Each line tells where the shutter is, where it should be and why. Touch it to move
the shutter, or its padlock to keep it as it is and to give it back to the plan.
Above are the switch that drives the shutters, the season choice, the forecast
maximum and the release of all shutters. Only administrators see these: the other
users have the shutters and their padlocks.

This is not only the card: whatever a user who is not an administrator goes
through, the integration refuses them the switch, the season choice and the release
of all shutters. A script they run acts for them, and is refused too; an automation
started by the time or a sensor is not. The shutters themselves are not protected:
they belong to another integration.

Everything is optional, and set in the card's editor:

```yaml
type: custom:shutter-planner-card
title: Bedrooms
show_controls: false # Only the shutters, without the controls of the house.
covers: # These shutters only, in this order.
  - cover.bedroom
  - cover.guest_room
```

## Limitations

- The general closing must happen before midnight.
- A move by hand is told from a command by the position alone: a shutter moved
  by hand to where it was sent last is not seen.

## Development

```sh
pip install -r requirements_test.txt ruff
ruff check . && ruff format --check .
pytest
```

The rules live in `custom_components/shutter_planner/engine.py`, without any
dependency on Home Assistant.
