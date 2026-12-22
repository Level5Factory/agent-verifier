# Security

**Report a vulnerability** in private, through "Report a vulnerability" under this repository's Security tab. Please do not open a public issue for one.

**What to know before you use it:**
- A pack is code, and it runs with the rights of whoever runs `verify`. A pack given by `path` in `verifier.toml` runs from the repository that is checked. So `verify` on a stranger's branch runs that stranger's code, as its tests would. Where the result decides a merge, take `verifier.toml` and the packs from the branch merged into, and give the run no secrets.
- A check that finds nothing proves nothing beyond what it looks for. Each pack states its limits in [`docs/PACKS.md`](docs/PACKS.md).
- `disclosure` hides the terms it finds unless `show` is set. Keep the files that hold the terms outside the repository.

While the version is 0.x, only the newest version gets fixes.
