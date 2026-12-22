# What the verifier costs an agent, and how that stays low

An agent pays for every line that it reads. It pays again in each later request, because the whole conversation is sent every time. A prompt cache lowers that price, and does not remove it. So the verifier says nothing while all is well, and little when it is not. It never leaves out that something failed or could not be checked.

## 1. How to call it

- **From a git hook or a script, use `--quiet`:** `verify run pre-push --quiet --push "$@"`. It prints nothing when a check looked and all is well. A finding, a warning, a broken check, a file that nobody could read, and a run in which nothing was checked are all still told, but not a push of nothing. Findings at the level `shadow` are not, because that level is for trying a rule out. The exit code is the same with and without it.
- **Hand the agent the text, and keep the JSON for programs.** The JSON of one finding is almost twice as long, and it has no limit, because it leaves out nothing.
- **Add the answer at the end of the conversation.** A provider's prompt cache holds the start of a request, up to the first change ([Anthropic's guide](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)). An answer put into the system prompt changes that start each time, and everything after it is paid for in full again. At the end, it leaves what came before in the cache.
- **Know your harness's limit.** Claude Code, for one, takes 10,000 characters from a hook. Of a longer text it shows the agent [only the first 2,000](https://code.claude.com/docs/en/hooks). `verify run` alone does not fit such a hook, because only the exit code 2 holds a step back there, and the agent then reads standard error. For an agent's steps there is `verify decide`, and [`PROTOCOL.md`](PROTOCOL.md#3-the-decision) says what to hand on from its answer.

## 2. What an answer holds

- The gravest findings come first, and at most 10 of each rule at each level. The gravest one is always there, however much else there is to say.
- A fix that is the same for several findings is said once.
- Of a name or a message with more than 200 characters, the middle is cut out.
- Of up to 10 broken checks, the first error is named. The other errors and checks are counted.
- More than 10 files that nobody could read are sorted by their endings, the rarest first.
- What is left out is counted. `--full` prints it all, however long.
- Findings at the level `shadow` are only counted, with `--full` too. The JSON lists them.

The whole stays under 10,000 characters. The last line is always the verdict, with the full counts.

The same command on the same input gives the same text, byte for byte, at any time and in any copy of the repository. So a harness can see that the agent already knows an answer.

## 3. For whoever writes a pack

- Keep `why` and `fix` to 200 characters each, or their middles are cut out. Most need fewer than 100. A test holds the packs here to it.
- Say in `why` what is wrong, and in `fix` what to do, so that the agent need not look anything up.
- Use the same words for the same `fix`. Put what differs, such as a name or a number, into `why`.
- Leave out the time, a duration, a random name, an object's address and the path of the folder that the repository is in, in the message of an exception too.

## 4. How it stays so

[`tests/test_cost.py`](../tests/test_cost.py) records the length of typical answers in characters, and of the longest one that a search found. It runs on every pull request. It fails when an answer grows. It also fails when one shrinks, so that the lower number is recorded and kept. If yours grew, make it shorter, or say in the pull request what the agent gets for it. Then record the new number.

It counts characters and not tokens, because the tokens in a text depend on the model, and counting them needs the network.
