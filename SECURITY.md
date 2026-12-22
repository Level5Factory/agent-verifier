# Security

**Report a vulnerability** with "Report a vulnerability" under this repository's Security tab, which only the maintainers can read. If the button is not there, open an issue that says you found something and nothing about what it is, and a maintainer will give you a private way to send it.

**What to know before you use it:**
- A pack is code, and it runs with the rights of whoever runs `verify`. A pack given by `path` in `verifier.toml` runs from the repository that is checked. So `verify` on a stranger's branch runs that stranger's code, as its tests would.

  Where the result decides a merge, take the configuration and the packs from the branch merged into, so that a change cannot loosen its own check:

  ```sh
  git worktree add ../trusted origin/main
  verify --config ../trusted run pre-merge --base origin/main --branch "$BRANCH"
  ```

  `BRANCH` holds the name of the change's branch, which git does not know where a build server checks out a commit.

  The change's own `verifier.toml` and packs are then checked like any other file, and not run. Start it as `verify`, not as `python -m agent_verifier`, which would import modules from the current folder. Give the run no secrets.
- An agent that is checked at each step with `verify decide` or `verify serve`, and that can write to `verifier.toml` or to a pack, can loosen its own checks. Keep both in a folder that it cannot write to, and name that folder with `--config`.
- A check that finds nothing proves nothing beyond what it looks for. Each pack states its limits in [`docs/PACKS.md`](docs/PACKS.md).
- `disclosure` hides the terms it finds unless `show` is set. Keep the files that hold the terms outside the repository.

While the version is 0.x, only the newest version gets fixes.
