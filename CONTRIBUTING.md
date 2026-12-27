# Contributing

The rules are in [`AGENTS.md`](AGENTS.md), for people and agents alike. To write a pack, read [`docs/PACKS.md`](docs/PACKS.md).

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
python3 -m pytest -q                      # every test, the packs' own included
python3 docs/roadmap/check_roadmap.py     # the roadmap
verify test                               # the packs' fixtures
verify test PACK --damaged                # the same ones damaged, before the first review of a change to a pack
verify run pre-merge --all                # this repository, by its own packs
python3 bench/bench.py                    # the bounds on speed; no workflow runs it, so say in the pull request that it passed
```

A change comes with a test that fails without it. A new check comes with a fixture that it must find something in, and one that it must not. An answer that grows needs a reason, as [`docs/COST.md`](docs/COST.md) says.

Unless you say otherwise, what you contribute is licensed as the [README](README.md) says: `MIT OR Apache-2.0`.
