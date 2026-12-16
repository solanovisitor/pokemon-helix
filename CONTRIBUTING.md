# Contributing

Start with a small, reproducible improvement. Useful first contributions include
clearer experiment explanations, synthetic failure cases, accessibility feedback
and the [open roadmap](docs/roadmap.md). Explain the player or contributor problem
in an issue before starting a broad feature or save-format change.

## Set up and check your change

Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Clone your fork, then select the source line you are changing:

```sh
git clone https://github.com/YOUR-USERNAME/pokemon-helix.git
cd pokemon-helix
make setup
make demo
make test
make smoke
```

Those commands cover the root V18 tools. For current adaptive gameplay, run from
the same repository root:

```sh
make setup-adaptive
make bootstrap-adaptive
make test-adaptive
```

Adaptive checks also need a C/C++ compiler and Node.js. Its first bootstrap
downloads the public upstream history; later invocations verify the existing
source. `make test-adaptive` runs offline and never bootstraps implicitly.
Keep the two locks and native bundles separate. See [adaptive setup](adaptive/README.md).

Setup may download Python and locked dependencies. The demo and tests use synthetic inputs and require
no API keys, emulator, personal files or retained game packages. The socket smoke
uses temporary local data and loopback networking. See [verification](docs/verification.md)
for the restricted container check.

Install a C compiler (`clang` or `cc`) for the native model/preferences tests.
The `generation` extra runs the offline Deep Agents tool-binding test too.
See [agent tools](docs/agent-tools.md) for deterministic producer and asset examples.

## Keep responsibilities clear

Use Python for bounded host computation, Lua for the emulator bridge, and
C/event scripts for native game behavior. See [architecture](docs/architecture.md).
Validate lengths, identifiers, enums and current request bindings. Keep networking
and inference off the emulator's frame loop. Deterministic fixtures are the
default; live inference must be an explicit, separately bounded integration.

The public native source is a patch and overlay against a pinned upstream, as
explained in [native source setup](rom-source/README.md).
Preserve upstream history, authorship and notices. Do not copy unrelated local
development history into this repository or widen the [license](LICENSE) to
third-party game content.

Never upload ROMs, saves, savestates, credentials, personal genetic files, personal
profiles, conversations or private authoring material. Reproduce problems with
synthetic inputs. Report vulnerabilities using [SECURITY.md](SECURITY.md), and
follow the [code of conduct](CODE_OF_CONDUCT.md).

## Open a pull request

After reviewing and staging selected paths, run `make check-public`. When paths
change, update `public-files.txt`; when adaptive files change, update their
SHA-256 entries in `adaptive/SOURCE_MANIFEST.json`. The
[publication workflow](docs/publication.md) defines the native bundle checks.

Describe the problem, resulting behavior, commands you ran and remaining limits.
Use focused tests for changed behavior; do not claim the historical game suite
ran against this public export. New native gameplay claims require the exact
compiled ROM in mGBA, inspected screenshots, state assertions and ordinary
Save/Continue evidence. Record source/package/ROM identities without distributing
the ROM or real player data. Host checks alone cannot establish playability.

Keep original saves untouched, use isolated test data and release injected inputs.
Changes must preserve existing individual identities and histories. V14 remains
the accepted local default; candidate status and CORAL's blocked birth do not
change merely because a pull request passes CI.
