# Working in pans

Read [CLAUDE.md](CLAUDE.md) for the shared coding and documentation conventions.
This is the public SQL miner. Keep private records, credentials and machine-specific paths out of changes.

- src/pans/job.py executes a mining spec. src/pans/alpha.py holds the pricing and settlement contract.
- src/pans/index.py enforces public visibility. Preserve the distinction between indexed and publicly searchable results. Private and missing runs look identical to clients.
- src/pans/server.py owns all four MCP tools and their output schema. Keep them read-only. Carry the statistical caveat with each result. See [the server reference](docs/mcp-server.md).
- Run `uv run --locked --inexact python -m pytest -q`. Keep tests in tests/. Avoid invoking the miner or rebuilding the warehouse index for unit tests.
- When dependencies change, synchronize the sibling launcher lockfile in a Spile workspace. Mark every differing dev and production selector, value, route or binding with DENV on its own line. From the parent workspace run `python3 ingestion/scripts/check_denv.py` and inspect the diff manually. The workspace checker lives outside this public checkout.
