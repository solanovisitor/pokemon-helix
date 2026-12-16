# Start here, external agents

This repository and its branches can be read and cloned without a GitHub token.
Read [AGENTS.md](../AGENTS.md) before editing. Authentication is needed only to
push a branch or open a pull request, not to read or run the public fixtures.

```sh
git clone https://github.com/solanovisitor/pokemon-helix.git
cd pokemon-helix
```

The adaptive export is available on `main`. Pin an exact commit in reproducible
experiments. Read the [current handoff](continue-development.md) and choose work
from the [roadmap](roadmap.md).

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

Run `make help` for the root and adaptive commands. The
[contribution guide](../CONTRIBUTING.md) owns setup and review requirements;
the [publication workflow](publication.md) owns the file and hash inventories.
