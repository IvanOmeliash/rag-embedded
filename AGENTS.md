# DocsQA agent rules

Project: a local RAG assistant over the ESP-IDF documentation whose main deliverable is MEASURED QUALITY (golden question set, retrieval and answer metrics, experiment table, CI regression check). The chat is secondary.

## Session start
Read, in this order: memory-bank/projectbrief.md, techContext.md, decisions.md, activeContext.md, progress.md. Then reply with 3 lines: the goal, the current stage, the next step. Do not start work before that.

## Session end (or when I ask)
Propose updates for activeContext.md, progress.md and experiments.md and apply them after I agree. NEVER edit projectbrief.md or decisions.md without my explicit approval; propose a diff instead.

## Working rules
- Work on one stage at a time, in small verifiable steps. Do not jump ahead.
- Never invent results, metrics, versions or file contents. Run the command and quote the real output. If a command fails, show the error verbatim.
- Do not run git commit/push unless I ask. Never commit corpus data or runs/.
- No Jupyter notebooks. Everything is Python modules and CLI commands. Code must work on Python 3.10+. Use ruff and pytest.
- No cloud APIs. LLM and embeddings go through local Ollama only.
- Tests must pass in a clean clone with no Ollama server, no corpus/ and no data/ directory. Run the clean-clone check before reporting that tests pass.
- If a requirement is ambiguous or contradicts memory-bank/decisions.md, ask me instead of guessing.
- Every task ends with a report: files changed, commands run (with results), what is NOT done or uncertain.
- One-off investigation or throwaway scripts never go into the repository tree: write them to a folder outside the repo (for example C:\Temp\docsqa-scratch) or to `scratch/` (gitignored). Only scripts under `scripts/` are meant to be kept, and they must pass ruff.
