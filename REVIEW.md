# What a review looks for here

This is for the reviewer, beside the rules in [`AGENTS.md`](AGENTS.md). Block a change that does one of these:

- **It lets a fault pass for success.** An error, a missing input or an empty configuration is reported as if a check had passed. A check that could not run has to say so.
- **It adds or changes a check without both examples:** one that the check finds, and one that it leaves alone.
- **It puts a network call or a language model where every tool call or message waits for it.**
- **It describes something as working that is only planned.** The design is ahead of the code here, so the documents have to say which is which.
