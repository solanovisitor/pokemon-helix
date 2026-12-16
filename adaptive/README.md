# Adaptive Helix source

This is the reviewed public source export of the newer development line:
personalized projects, segmented continuation, stored unfinished work, renewable
field research, scoped NPC context and Jev tactical integration. It is separate
from the established root V18 demo and its later public furniture artwork.
Run commands from the directory shown: the two trees have independent locks.

Source baseline: host `4504d96c038b9202cf7330f1d42aad2372cf4473` and native
`b3e2135d6d886f500c1d648bd1aeadd6f613c91b`. These identify development inputs;
you do not need access to their repositories. All required exported sources are
here. Uncommitted work in other development checkouts is not part of this pin.

The published native bundle substitutes synthetic identities and placeholder
artwork and disables accepted founder/adventure packages. Private authoring
policy is replaced with the root repository's synthetic public policy.
Consequently this is **not the exact historical playable ROM**, a complete public
campaign, or compatibility with accepted saves. No ROM or save is distributed.
V14 remains the accepted development default and CORAL remains blocked.

## Reproduce source and tests

Install Git, uv, a host C/C++ compiler and Node.js (used by the coach UI tests).
From the repository root:

```sh
uv sync --project adaptive --locked --python 3.12 --extra generation
python3 scripts/bootstrap-game.py --bundle adaptive/native-source --destination adaptive/game
cd adaptive
make -C game/tools/preproc
uv run --offline --frozen python -m unittest discover -s tests -v
```

Bootstrap downloads only the public RHH upstream, pins its full history, applies
the reviewed patch and overlay, and verifies hashes. It never resets an existing
checkout. Repeating it checks that nothing changed. A bundle update requires a
fresh destination. `game/`, environments and all runtime state stay ignored.
The selected suite exercises host behavior and native C harnesses. It does not
run mGBA or establish physical handheld compatibility.

The `generation` extra runs the real SDK with injected deterministic models.
No API key, paid provider, private service, personal profile or retained save is
needed for these tests. Historical launch/build/evidence scripts are source for
maintainers; their default `artifacts/` packages are not shipped and are not a
public quickstart. In particular, the adoption script requires an explicitly
qualified complete gameplay package, not this disabled-package source bundle.

## Where to work

| Area | Files |
| --- | --- |
| Graphs, typed choices, costs and admission | `game_agents/quest_program.py`, `quest_program_composition.py` |
| Model-authored programs and episodes | `game_agents/quest_program_producer.py`, `quest_episode_producer.py` |
| Segments, saved history and parked projects | `game_agents/quest_segments.py`, `companion/archive_chain.py`, `inactive_projects.py` |
| Native capabilities and execution | `gameplay/native/`, `native-source/overlay/src/helix_dynamic.c` |
| Trainer and NPC context | `companion/native_trainer_context.py`, `npc_game_context.py`, `npc_time_context.py` |
| Renewable collection and processing | `companion/field_research.py`, `native-source/overlay/src/helix_expedition.c` |
| Tactical feedback | `jev/`, `companion/jev_*`, native forecast/replay/training sources |
| Runtime transport | `companion/quest_program_service.py`, segment/successor services, `bridge/` |

The available capability catalog bounds all proposed actions. A model cannot
create a new tool, encounter, map, item or clinical effect by writing prose.
Authoring, admission, native confirmation and saved completion remain distinct.

Next steps are complete public synthetic package construction, exact-ROM mGBA
qualification, broader failure coverage, measured live authoring quality and
storage capacity work. The pinned native development candidate had only 444
bytes of free EWRAM; measure this public variant before expanding residency.
Breeding/evolution, shared-world ownership and a market are not delivered here.

See [external-agent entry](../docs/external-agents.md),
[publication checks](../docs/adaptive-publication.md),
[Gym integration proposal](../docs/gym-integration.md) and
[license boundaries](../docs/licensing.md).
