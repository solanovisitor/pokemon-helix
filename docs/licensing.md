# License boundaries

The [MIT license](../LICENSE) covers the original Helix Python code in
`companion/`, `genetics/`, `game_agents/`, `scripts/` and `tests/`; original Lua in `bridge/`;
the shell/Python/container configuration in `platform/`; project configuration,
GitHub templates/workflows, and original prose documentation.

The same boundary applies to their original host/tooling counterparts under
`adaptive/`, including original Python in `science/`, `expansion/` and `jev/`.
Native C/event code, C harnesses incorporating native game definitions,
`adaptive/native-source/`, `adaptive/game/`, and externally sourced records in
`adaptive/data/` are excluded from MIT. The native bundle preserves the same
RHH/pret provenance. Its reused graphics come from the already reviewed public
bundle; accepted private packages and their artwork are not exported.

**Excluded:** all of `rom-source/`, the fetched `game/` checkout, images and
other media (including `docs/media/`), upstream patch context, third-party
code/assets, externally sourced reference records and font/character metrics in
`examples/`, and Pokémon names, characters, logos and trademarks. No blanket
open-source license is granted for the game or artwork. Original prose that
describes those materials does not change their rights.

The native patch includes edits to upstream files, and the overlay integrates
with that game. The pinned upstream has no root license; specific upstream
tools retain their separate notices. Excluding these materials avoids
misrepresenting them as MIT software. Public availability is not a grant of
rights in third-party content.

New contributions should state their origin and preserve applicable notices.
Submit original contributions to the MIT-covered portions under MIT. Any other
material needs explicit provenance and an independently appropriate permission;
do not assume that a contribution to this repository changes upstream rights.
See [attribution and media provenance](attribution.md).
