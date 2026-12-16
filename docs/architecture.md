# Architecture

The game keeps ordinary gameplay and saved decisions native. A bounded host
service can calculate an experiment; the ROM remains responsible for deciding
whether that result applies and whether an item is consumed.

```text
GBA C / event scripts ← bounded mailbox → desktop mGBA Lua
                                              ↕ loopback
                                      Python lab service
                                              ↓
                               deterministic assay + local journal
```

This diagram describes the root laboratory service. The public demo calls the
assay directly. It does not start an emulator, load a save, create a Pokémon or
replay an accepted individual's history.

## Repository boundaries

| Location | Responsibility |
| --- | --- |
| Root `genetics/`, `companion/`, `game_agents/` | V18 demo, synthetic genetics, bounded lab/dialogue services and draft producers |
| Root `bridge/`, `rom-source/` | V18/furniture Lua transport and native patch/overlay |
| `adaptive/companion/`, `adaptive/game_agents/` | Current quest planning, typed context, memory, publication and continuation services |
| `adaptive/gameplay/native/`, `adaptive/jev/`, `adaptive/expansion/` | Native implementations/templates and their host harness inputs |
| `adaptive/bridge/`, `adaptive/native-source/` | Adaptive transport and separately pinned native reconstruction bundle |
| `platform/rg34xx/` | Service smoke and platform preparation; not a complete device port |
| `tests/`, `adaptive/tests/` | Separate suites, run using their corresponding locked environments |

Both source lines remain available. `game/` and `adaptive/game/` are ignored
reconstructions, not versioned source directories. The native bundles, synthetic
identity bindings and environment locks are not interchangeable. Trace changes
to their owning source and update the corresponding manifests; see
[publication](publication.md) and the [consolidation gate](roadmap.md#consolidation-and-capacity-gates).

## Adaptive runtime

The companion captures bounded trainer/resource/context snapshots. A producer
authors or replays typed quest graphs within the installed capability catalog;
independent admission checks all paths before publishing immutable payloads.
Native code presents choices, rechecks prerequisites and applies consented effects.
Saved checkpoints, archive links and explicit successor approval preserve history
across segments, paused projects and reconnection. NPC summaries project only
the currently bound state; prose does not establish a completed or saved action.

These host/native components have [public harness evidence](adaptive-publication.md).
They still need a complete synthetic gameplay package and their own exact-ROM
play qualification. The [Gym proposal](gym-integration.md) would reuse presentation
patterns while keeping clinical tools, clocks and grading in Gym; no Gym adapter
is present today.

The [native export](../rom-source/README.md) does not supply the generated founder
and adventure packages used by the recorded local build. A successful upstream
bootstrap is source reconstruction, not proof of a playable or save-compatible
Helix release. The same distinction applies to the adaptive bundle.

## The indicator model

`helix-indicator-hill-v1` describes one fictional culture's response to a stimulus:

```text
signal(s) = round_half_up(10 + 80 × s² / (500² + s²)), 0 ≤ s ≤ 1000
```

Integer arithmetic makes results deterministic. Sheltered probes at 0, 50 and
100 give 10, 11 and 13 (center 11, range 3). Exposed probes at 450, 500 and 550
give 46, 50 and 54 (center 50, range 8). These are controlled probe conditions,
not independent biological replicates. Parameters are fictional and uncalibrated;
the model does not read Pokémon DNA or demonstrate heredity, real biology or
genotype-by-environment interaction. Predictions are compared with the observed
response; they do not change the readings or interpretation.

Requests bind the condition and prediction to bounded identifiers, quest revision
and a state commitment. Verification recalculates the result against the current
expected binding. Unsupported fields and malformed values are refused. Hashes
check integrity and context; they do not authenticate ownership.

The service handles computation outside the emulator's frame loop, journals
complete results, bounds work and supports replay/cancellation. A host journal
entry is not a native Save acknowledgment. The native side must recheck context,
items and admitted results before applying an effect. The current transport is
loopback-only and provides no shared-world authority.

## Platform limits

The usual libretro mGBA frontend lacks the desktop Lua bridge used here. An
RG34XX adapter needs explicit mailbox bounds, scheduling, cancellation, controls
and normal-save proof on physical hardware. Linux ARM64 container checks cover
the Python service and host C model, not the emulator or GBA CPU. Offline reset
returned the host-backed language preference to English in the historical V17
setup. The later V18 candidate adds
native saved EN/PT language; its [verification](verification.md) remains scoped
to that build. Neither result establishes physical-device support.
