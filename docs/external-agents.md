# Start here, external agents

This repository and its branches can be read and cloned without a GitHub token.
Read [AGENTS.md](../AGENTS.md) before editing. Authentication is needed only to
push a branch or open a pull request, not to read or run the public fixtures.

```sh
git clone https://github.com/solanovisitor/pokemon-helix.git
cd pokemon-helix
```

Until the publication PR is merged, fetch and switch to
`codex/external-agent-access` to obtain the adaptive export described below.
Use an exact commit in reproducible experiments.

| Goal | Entry point |
| --- | --- |
| Run the small synthetic laboratory demo | [Root quickstart](../README.md#getting-started) |
| Read and test the newest exported gameplay implementation | [Adaptive source](../adaptive/README.md) |
| Understand the game's existing experience | [Features](features.md) and [development status](adaptive-publication.md) |
| Design the clinical benchmark presentation | [Gym integration](gym-integration.md) |
| Reconstruct the earlier public V18/furniture source | [Root native bundle](../rom-source/README.md) |

The adaptive tree contains the newer host code and a separate native bundle;
do not mix its modules, lock or native source with the root V18 demo. Both trees
use public dependencies. No private repository, developer-specific home path,
credential service or accepted game save is a prerequisite for documented checks.

## Continuation brief

Start by reproducing the relevant public tests. Select a bounded task, inspect
the existing implementation and retain its protocol, saved identities and
once-only effects. Do not reimplement segmented quests or NPC context based on
the older V18 handoff: their newer implementations are in `adaptive/`.

For a playable increment, first prepare an explicitly synthetic complete package
with its own identities and save namespace. Preserve source provenance and the
public sanitizations. Build and play the exact ROM in mGBA, inspect screenshots,
assert state and ordinary Save/Continue, and distinguish that evidence from host
tests. Keep inference out of the frame loop. Live calls require explicit budget
and configuration; fixtures remain the default.

The Gym document is a proposal. Do not claim an integration or change Gym scoring
until an adapter and parity evidence exist. Start with a public read-only replay.
Private evaluation cases, gold answers and runtime user data must never become
public fixture inputs.

Commit reviewed paths, update `public-files.txt` and the adaptive source manifest,
run the publication checks, then submit a PR. Preserve the existing license
boundary; source availability does not relicense Pokémon or third-party assets.
