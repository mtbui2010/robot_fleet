---
hide:
  - navigation
---

# robot_fleet

**A fleet manager that knows no robot by name. It decides who does which goal and when. Each robot decides how.**

You give the fleet a request in words, for example "put the cup on the table and the book on the shelf". One robot reads the request and returns a list of typed goals. The manager builds a plan from the goals. It reads the plan back to a person and waits for approval. Then it sends each goal to a robot that can do it.

The manager contains no robot, place, object or language. These are declared in one file, `fleet.yaml`. This is the main idea of the project. The same manager code drives a symbolic robot, a simulated kcare robot, and any other robot that offers the documented robot_agent interface.

In the [robot as a body](https://mtbui2010.github.io/robot_agent/start/body/), this repo is the **many bodies** part: it shares work among several whole robots. See [Where robot_fleet fits](start/where-it-fits.md).

```mermaid
flowchart LR
  P["person or dashboard"] -- "REST + WebSocket" --> M["robot_fleet<br/>manager"]
  Y["fleet.yaml<br/>(declared data)"] --> M
  M -- "HTTP + WebSocket<br/>(documented seams)" --> A["robot_agent<br/>robot A"]
  M -- "HTTP + WebSocket<br/>(documented seams)" --> B["robot_agent<br/>robot B"]
```

SOURCE: `CLAUDE.md` and `docs/SPEC.md` of this repo.

## Start here

1. [Key ideas](start/key-ideas.md): the design in six short ideas.
2. [Architecture](start/architecture.md): the parts of the manager and one request followed through them.
3. [Run the fleet manager](start/run-the-fleet.md): the commands. Not run for this site.
4. [Generality](concepts/generality.md): what is data, what is code, how to add a robot, and what is not claimed.

## Where to go

| If you want to ... | Read |
|---|---|
| Understand why the manager has no robot facts in code | [Generality](concepts/generality.md) |
| Add a robot to a fleet | [Generality: add a robot](concepts/generality.md#add-a-robot-one-entry-in-fleetyaml) and [fleet.yaml](reference/fleet-yaml.md) |
| See where the language model and the behaviour tree meet | [Dialogue and the LLM + behaviour tree](concepts/dialogue-and-llm-bt.md) |
| See how goals get robots, locks and failure handling | [Assigning work, conflicts and failures](concepts/assigning-work.md) |
| Call the manager from a dashboard | [HTTP and WebSocket API](reference/api.md) |
| Know what does not work yet | [Known limits](reference/known-limits.md) |

## How to read the labels on this site

Each claim carries a label when it is not obvious.

- **SOURCE**: written in a file of this repo or of robot_agent. The file is named.
- **MEASURED**: a number that a test or a run produced. The condition is named.
- **ASSUMED**: a value chosen by the authors, not measured.
- **not verified**: the author of this page did not check it.

## What was checked for this site

- The pages were written from the repo files: `CLAUDE.md`, `docs/SPEC.md`, `docs/API.md`, `docs/dialogue.md`, `docs/CHANGELOG.md`, the demo configs, the module headers, and `docs/fleet_seams.md` of robot_agent.
- No server, no robot and no simulator was started for these pages. Every command shown is **not run** here.
- The repo test suite was **not run** for this site.
- Tests that the repo says it has are named, but their results are not repeated here.
