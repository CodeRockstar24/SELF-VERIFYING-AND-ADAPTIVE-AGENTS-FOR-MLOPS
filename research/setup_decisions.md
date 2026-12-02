# Step 1 setup decisions

- Workspace: the user's existing `agentP2` VS Code folder.
- Initial contents: only a broken `.venv` pointing to missing Python 3.12.2;
  its site-packages contained pip, with no existing project source.
- Preservation: retain that environment under `.venv.broken-20261201`.
- Python: minimal per-user official Windows x64 installation; a fresh isolated
  `.venv` holds all project packages. No environment-policy changes are required.
- Pin the local interpreter series to 3.14 and record exact resolved dependencies.
  This is a reproducibility choice for this machine, not an assertion that the
  research approach requires that Python version on every platform.
- Storage cap: target no more than 5 decimal GB for the local setup, below the
  requested 5-6 GB maximum. Report component sizes and measurement limits.
- Use binary wheels and disable pip's download cache. Do not install build
  toolchains, Docker, Kubernetes, WSL, notebooks, training frameworks, or local LLMs.
- Use the Python standard-library SQLite module for later action journaling.
- No provider SDK or Kubernetes client is needed for Step 1. Integration will use
  reviewed interfaces and explicitly labeled test doubles before live adapters.
- Full 2025 taxi data and model training belong to Member 3. Member 1 can develop
  verification/evaluation against small fixtures without owning that pipeline.
- No remediation capability or research result is claimed by the project scaffold.

Official installation references:

- https://www.python.org/downloads/release/python-31410/
- https://docs.python.org/3.14/using/windows.html

The official installer SHA-256 was checked before execution:
`92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965`.
The signed publisher was also checked as Python Software Foundation.
