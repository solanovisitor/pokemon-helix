# Working agreements

- Read README.md and the relevant public docs before editing.
- For current adaptive gameplay, read docs/external-agents.md and adaptive/README.md.
- Root V18 tools and adaptive/ are separate source lines with separate locks and native bundles. Do not mix them.
- Use uv and the locked Python environment. Default to deterministic fixtures.
- Keep C/event source in its owning native bundle or adaptive source directory,
  emulator glue in Lua, and host work in Python. Reconstructed game/ checkouts are
  ignored build inputs, not the publication source of truth.
- Preserve the pinned RHH/pret upstream history and notices.
- Treat host/model output as bounded data, never executable authority.
- Keep networking and computation off the emulator frame loop.
- Never commit ROMs, saves, credentials, personal data or private authoring stores.
- Native changes need an exact build identity, inspected mGBA screenshots,
  state assertions and isolated ordinary Save/Continue tests before play claims.
- Do not reuse local accepted identities or saves for public fixtures.
- V14 is the accepted development default; later source/candidate exports do not
  promote a release. CORAL stays blocked.
- docs/roadmap.md owns next steps; docs/continue-development.md owns the current handoff.
- Use make check-public for publication checks and make test-adaptive for the
  adaptive suite after its explicit setup/bootstrap. Update inventory hashes for
  changed adaptive files; preserve recorded baseline revisions as provenance.
- Keep docs short and distinguish implemented behavior, proposals and unknowns.
