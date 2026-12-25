# A corpus of recorded inputs

Invented, from everyday uses of agents: a support desk, a travel desk, a documentation site and a data team. No message here was ever sent to anyone, and no name, address or number belongs to a real person. Each line of `events.jsonl` is one event of the harness protocol ([`docs/PROTOCOL.md`](../../docs/PROTOCOL.md)), and `change.diff` is a diff as a version control tool writes it. `tests/test_corpus.py` reads them into the model with no team's rules.

Issue #3 names files and records too. Files come from a repository through `agent_verifier.edge.repository`, which has its own tests; records have no reader yet, so that part of #3 is still to come.
