# Architecture

!!! abstract "In this page"
    - The manager is a small set of modules in `robot_fleet/`.
    - Pure modules decide. Edge modules talk to robots and to the dashboard.
    - One request is followed from the dashboard to the robots and back.

## The parts

```mermaid
flowchart TB
  UI["dashboard or script"] -- "REST / WS /ws/fleet" --> API["api.py<br/>FastAPI routes"]
  API --> ORCH["orchestrator.py<br/>asyncio, one task per released goal"]
  ORCH --> GR["graph.py (pure)<br/>goal graph"]
  ORCH --> SCH["scheduler.py (pure)<br/>who and when"]
  ORCH --> LK["locks.py (pure)<br/>exclusive places"]
  ORCH --> VO["voice.py, readback.py, narrator.py<br/>the fleet's one voice"]
  ORCH --> REG["registry.py<br/>manifests, lost robots"]
  REG --> SP["spoke.py<br/>HttpSpoke per robot"]
  SP -- "HTTP + WS" --> R["robot_agent processes"]
  CFG["config.py<br/>reads fleet.yaml"] --> ORCH
```

SOURCE: module list of `robot_fleet/` and `docs/SPEC.md` sections 4 to 6b. Line counts were measured by `wc -l` on this checkout (b356270): `orchestrator.py` 632, `scheduler.py` 206, `graph.py` 102, `locks.py` 36.

| Module | Role | Pure? |
|---|---|---|
| `config.py` | Loads and checks `fleet.yaml`. A file with no `source` label and no `assumed: true` is refused. | reads a file |
| `graph.py` | Builds the goal graph. A goal comes after another when they share an object or a place. | yes |
| `scheduler.py` | Marks goals ready, picks a feasible robot, handles an outcome. | yes |
| `locks.py` | Holds exclusive logical places, all-or-nothing, in sorted order. | yes |
| `assign.py`, `history.py`, `assign_feed.py` | Optional choice by measured time and robot health. | mostly |
| `kinds.py` | Reads goal kinds and footprints from the robot's manifest. | yes |
| `registry.py`, `spoke.py`, `ports.py` | One spoke per robot. `Spoke` is a Python protocol. | edge |
| `orchestrator.py` | The loop that ties the parts together. | edge |
| `voice.py`, `readback.py`, `narrator.py`, `voice_packs/` | The fleet's sentences. Wording is data. | mostly |
| `preflight.py` | Warns about robots of the config that do not answer. It never blocks the start. | edge |
| `api.py`, `api_edit.py`, `events.py` | HTTP and WebSocket for the dashboard; runtime fleet editing. | edge |
| `fakes.py` | `FakeSpoke`, a robot with no sockets, for tests. | test aid |

## One request, step by step

```mermaid
sequenceDiagram
  participant P as person
  participant M as manager
  participant A as robot A
  participant B as robot B
  P->>M: POST /fleet/requests {text}
  M->>A: WS /ws/agent, option goals_only
  A-->>M: understand event: typed goals
  M->>P: say readback, state awaiting_approval
  P->>M: POST /fleet/plans/{id}/approve
  par goal g1
    M->>A: WS /ws/agent, goals, client_ref, busy refuse
    A-->>M: events, then done
  and goal g2
    M->>B: WS /ws/agent, goals, client_ref, busy refuse
    B-->>M: events, then done
  end
  M->>P: say plan_done
```

SOURCE: `docs/SPEC.md` sections 5 and 6, `docs/dialogue.md`. The order of events is what the docs describe. It was not recorded from a run for this site.

Notes on the steps:

1. **Understand.** The manager picks one robot (`understand_with`). That robot may ask the person a question. The question is relayed as a `question` event.
2. **Plan.** The manager builds the graph and a preview of which robot takes which goal. The plan waits in state `awaiting_approval`.
3. **Run.** After approval, each ready goal needs an idle feasible robot and its exclusive places. The manager then opens one socket to that robot.
4. **End.** Each goal ends with an outcome. The manager frees the locks and releases goals that were waiting.

## What the manager imports from robot_agent

The rule is: only `robot_agent.contract`. MEASURED by the author of this page: a search for `import` lines naming `robot_agent` in `robot_fleet/*.py` found none in this checkout. The manager reaches robots over the network, not through Python imports. `make lint` checks the rule with `tools/lint_arch.py`, and `tests/test_lint_arch.py` tests that checker. `make ci` runs lint and tests. Neither was run for this page.
