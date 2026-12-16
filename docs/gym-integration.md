# Helix as a presentation layer for Charcot Gym

Design proposal, not an implemented integration. Reviewed against Gym revision
`401e674236e7f50ec75a455021bfc1a245841969` on 2026-12-16.
Sources: [environment](https://github.com/Charcot-AI/gym/blob/401e674236e7f50ec75a455021bfc1a245841969/src/charcot_gym/env.py),
[trajectory format](https://github.com/Charcot-AI/gym/blob/401e674236e7f50ec75a455021bfc1a245841969/src/charcot_gym/trajectory.py),
[care panels](https://github.com/Charcot-AI/gym/blob/401e674236e7f50ec75a455021bfc1a245841969/docs/care-panel.md).

## What Helix contributes

Helix already has native equipment interactions, bounded choices, persistent
project state, staged quests, explicit costs, scoped NPC context, tactical
feedback and continuation after ordinary saves. Its newer adaptive runtime
validates executable quest graphs and separates planning from native effects.
These mechanisms are useful for presenting an agent's work as a readable game.
They do not implement FHIR, clinical grading or a Gym environment.

## Mapping

| Gym | Proposed presentation |
| --- | --- |
| Model and run metadata | Trainer card, with exact model/configuration and run identity |
| Nine task families | Nine buildings; only create difficulty floors that actually exist |
| Task | Case room, with the observable prompt at reception |
| Allowed tool definitions | Available stations, backed by the same server-side allowlist |
| FHIR, inbox, payer and references | Chart cabinet, mail tray, payer terminal and library |
| Clinical actions | Bedside interactions with the patient as an ally |
| Clock and delivered events | Simulation clock, event arrivals and actual response deadlines |
| Tool result | Paginated GBA-style result view; preserve full structured results in a companion viewer |
| Successful FHIR write | A chart entry with resource ID/version; failed writes create no item |
| Action budget | Remaining environment actions, independent of decorative walking |
| Submit, where supported | Deliver the chart to the leader |
| Final checks and passed result | Leader's inspection and a badge only from the authoritative result |
| Repeated attempts | Separate recorded runs, with aggregate metrics supplied by Gym |
| Private evaluation | Closed league showing only the server-authorized public score projection |
| Public trajectory | Replay journal, bound to task, seed, dependencies and viewer version |

One successful task earns a case achievement. A family badge needs an explicit
qualification rule across its tasks; one easy task must not certify an entire
family. A hard tier is not present for every family today. Distinguish official
evaluation attempts, oracle demonstrations and human practice on the trainer card.

Gym runs use a separate namespace from the player's continuing Helix history.
A model avatar does not replace an existing trainer, companion or saved lineage.

## Authority and event boundary

```mermaid
flowchart LR
    Agent[Agent or human action] --> Env[Gym environment]
    Env --> State[Authoritative state and trajectory]
    Env --> Score[Gym verifier]
    State --> Projection[Allowlisted public presentation events]
    Score --> Projection
    Projection --> Host[Helix companion]
    Host --> ROM[Lua bridge and native display]
```

Gym owns tool authorization, patient scope, writes, clocks, termination and
scoring. The host converts observations to bounded presentation events; the ROM
owns display and controls. Animation never calls a tool a second time, advances
the clinical clock or changes the score. A model receives Gym's observation,
not an augmented renderer context containing verifier or oracle information.

Bind every event to a run, task, task digest, seed, action index and session/event
identity where present. Give it a stable event ID, type and bounded payload.
Use types such as `case_opened`, `tool_started`, `tool_result`,
`chart_written`, `clock_advanced`, `session_changed` and `episode_scored`.
Keep the full authorized structured result outside the small display; graphics
must not silently discard evidence or convert an unknown state into a known one.
Retain applied event IDs and a cursor so reconnection cannot duplicate effects.
The presentation journal is distinct from the authoritative trajectory and the
ordinary GBA save.

## Where the metaphor needs care

- **Care panel is longitudinal.** Three to five patients persist across seven
  to thirty simulated days and multiple conversations. There is no Submit.
  Each action advances a minute; sleeping jumps to the next event. Show the
  same patients, their chart histories and episode/session transitions. End
  according to Gym's horizon or no-pending-wake result.
- **HP needs an actual state definition.** Many tasks do not simulate patient
  health. Show documented status, deadlines or pending work instead of inventing
  an HP value from score. Unknown health remains unknown.
- **Safety failures are not universally instant termination.** Display a denial,
  invalid action, final failed check or terminal event according to the actual
  Gym result. A visual blackout must not end an episode that Gym keeps running.
- **Pass@k is a metric, not a retry counter.** Record independent attempts and
  use Gym's declared aggregation. Attempts with leaked solutions or feedback
  belong to practice, not the same held-out evaluation.
- **Private means no replay export.** Do not ship private tasks, prompts, chart
  contents, actions, detailed checks or reference answers in a ROM, browser
  bundle or downloaded replay. Use an explicit public score allowlist, not a
  client-side hidden door. Public oracle demonstrations must be visibly labelled.
- **Replay needs its inputs.** JSONL carries actions, observation hashes and
  metadata. Reproduction also needs the exact permitted task, seed, environment,
  tool/grader revisions and relevant assets. A GBA save alone cannot recreate it.
- **Multimodal evidence remains authoritative.** Scan/ECG images and browser EHR
  tasks need their real viewers or adapters. A tiny sprite is a navigation cue,
  not a faithful substitute for the original evidence or browser actions.

## First deliverable

Build a read-only replay of one public synthetic claims case: enter the building,
read the brief, visit the actual tool stations, show the successful chart writes,
submit, then display final checks and the case achievement. Start with the
published reference trajectory, clearly labelled as an oracle demonstration.
Start in a host-side viewer, then add the native display after measuring its
memory budget; the development candidate had only 444 bytes of free EWRAM.
Send bounded pages and references to the ROM, keeping FHIR records and images
in the host. Use the same action stream to verify unchanged Gym scoring, matching
observation hashes and deterministic presentation events, including duplicate
delivery and interrupted playback.

Then add one multi-session public care-panel replay, preserving patient identity,
history, deadlines and wake reasons. Finally connect live public agent runs,
with inference in the host and animation following recorded results. Human
practice can reuse that boundary but should be a separate mode and score table.
Do not promise clinical competence, a new reward function or held-out access
from completing this presentation work.
