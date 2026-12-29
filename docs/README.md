# docs/ — what lives where

One folder per kind of document. The [context index](context-index.md) lists
the main documents; this file says where a new one belongs.

| Folder | Holds |
|---|---|
| [`architecture/`](architecture/) | How the system is built: [architecture-overview.md](architecture/architecture-overview.md) and the three structure maps (`modularity`, `modularity-target`, `loop-dispatch`). |
| [`flows/`](flows/) | How it behaves: [agent-loop-flow.md](flows/agent-loop-flow.md), the per-step sequence, and [drive-the-desktop-flow.md](flows/drive-the-desktop-flow.md), driving an application at executive altitude. |
| [`standards/`](standards/) | Rules the code follows: [python-conventions.md](standards/python-conventions.md), [quality-standard.md](standards/quality-standard.md). |
| [`tech-debts/`](tech-debts/) | What is known-broken, planned or unproven: [backlog.md](tech-debts/backlog.md). |
| [`interfaces/`](interfaces/) | Contracts between modules. Empty until one is written down. |
| [`modules/`](modules/) | Per-module documentation. Empty until a module needs more than its own README. |
| [`procedures/`](procedures/) | Step-by-step procedures: three are also served as skills, one is the screen worker's instructions. |
| [`adr/`](adr/) | Architecture Decision Records, append-only. |

[`context-index.md`](context-index.md) stays at this level as the entry point to the folders.

Moving a document means rewriting every live reference to it, in prose and code spans as well as
in links. Check that every relative link still resolves before committing.
