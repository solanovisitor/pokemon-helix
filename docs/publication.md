# Public checkout and updates

This repository is an intentional export from the Helix development workspace.
Its history begins with the reviewed public kickstart; local operator history,
private stores, generated packages and retained game evidence are not copied.
The engine's complete upstream Git history is fetched separately by
`scripts/bootstrap-game.py`, at the exact revision in `rom-source/manifest.json`.

The runnable boundary includes the root synthetic host tools and the separate
adaptive host/native harness suite. Each native bundle provides a reviewed text patch plus
an explicit overlay. The local accepted packages are absent and the public
fixture identities cannot be used with accepted/local saves. See
[native reproduction limits](../rom-source/README.md).

## Maintainer update workflow

The newer adaptive line is exported separately under `adaptive/`; its inventory
is `adaptive/SOURCE_MANIFEST.json`. Update each changed file's SHA-256 there and
run `make check-public` alongside the relevant suite below. Its native
bundle uses the same bootstrap format, with a separate manifest. Do not replace
the root V18 bundle or mix the two environments.

1. Create a branch in this public repository. Select source changes by explicit
   path; never copy a development tree, asset collection or artifacts directory.
2. Review origin, license and privacy before copying. Keep examples synthetic
   and all user data outside Git. Keep new native fixtures in the public namespace.
3. For native updates, regenerate the text patch against the pinned upstream,
   update overlay/result hashes and the bootstrap digest in the native manifest.
   Preserve upstream notices. Never install retained local packages into this export.
4. Update `public-files.txt` deliberately when paths change. Run `make check-public`
   and the checks appropriate to the changed source: `make test`/`make smoke`
   for root tools, `make test-adaptive` for the adaptive runtime, and container
   smoke for platform changes. Documentation-only edits need link/inventory checks;
   new or changed command wrappers must be exercised. CI retains all three jobs.
   Inspect `git diff --cached` and the full history of anything being pushed.
5. Verify changed setup/export paths in a new clone with a new environment.
   Native behavior claims additionally need a new compiled-ROM mGBA run with
   screenshots, state assertions and isolated Save/Continue checks.
6. Submit a PR with scope and evidence. Keep local acceptance and public CI
   results distinct; update [verification](verification.md) only with actual results.

CI uses read-only repository permission and pinned actions. It runs no emulator,
inference, publishing, deployments or ROM uploads. The filename/secret/link
checks are bounded safeguards, not a guarantee that every future contribution
is safe. Human review remains necessary.
