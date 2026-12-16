# Continue development

Read [AGENTS.md](../AGENTS.md), [the roadmap](roadmap.md),
[adaptive source](../adaptive/README.md) and the relevant
[verification record](verification.md). The current public implementation is on
`main`; no private repository or publication branch is needed.

## Select a concrete outcome

Choose one deliverable from the roadmap and state its acceptance evidence before
editing. Current quest execution, negotiation, NPC context and segmented
continuation already exist in `adaptive/`. The root V18 demo remains a separately
supported entry point with its own lock and native bundle.

For a public playable slice, prepare the smallest complete synthetic package
with new identities and save namespace. Use existing handlers and supported
capabilities. For a Gym slice, start with a public read-only replay in the host;
use [the integration contract](gym-integration.md) and preserve Gym scoring.
Neither direction authorizes private data, paid inference or changing accepted
companion history.

## Reproduce the relevant baseline

From the repository root, for adaptive work:

```sh
make setup-adaptive
make bootstrap-adaptive
make test-adaptive
make check-public
```

Setup/bootstrap may download dependencies and public upstream history. The test
command runs offline after setup and compiles only a host text preprocessor and
C harnesses. Root demo work uses `make setup`, `make test` and `make smoke`.
See [Contributing](../CONTRIBUTING.md) for prerequisites and scoped checks.

## Preserve authority and history

Keep inference and networking outside the emulator frame loop. Models propose
bounded data; native handlers recheck revisions, eligibility and costs after
player consent. Pending, rejected and ready results retain their actual meanings.
A timeout never chooses for the player. Replay must not repeat charges, births
or rewards; accepted packages and saved prefixes retain their original bytes.

Use only approved public context. Keep fixtures synthetic, preserve private
policy substitutions and public identity bindings, and keep generated stores,
ROMs and saves outside Git. V14 remains the accepted development default and
CORAL stays blocked. New live calls need explicit configuration and budgets.

## Verify and deliver

Run focused checks for the change and the relevant suite. For native behavior,
build the exact candidate and inspect mGBA screenshots alongside state assertions,
cancellation/failure recovery and isolated ordinary Save/Continue. Record source,
package/toolchain/ROM identities without publishing the ROM. Device acceptance
needs its own RG34XX run. Human feedback complements these checks.

Follow the [publication workflow](publication.md) for file lists and manifest
hashes. Document changed behavior, commands, evidence and remaining limits in
the owning document. Commit reviewed files, push a branch and open a PR against
`main`. Merge and release promotion require separate authorization. Keep failed
diagnostics and historical acceptance scoped to their original builds.
