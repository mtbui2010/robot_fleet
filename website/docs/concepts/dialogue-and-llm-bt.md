---
sources: [robot_fleet:docs/dialogue.md, robot_fleet:docs/SPEC.md, robot_fleet:docs/API.md, robot_fleet:docs/CHANGELOG.md, robot_fleet:robot_fleet/orchestrator.py, robot_fleet:robot_fleet/voice.py, robot_fleet:robot_fleet/narrator.py, robot_fleet:tests/test_dialogue.py, robot_agent:docs/bt_goal.md, robot_agent:docs/fleet_seams.md, robot_agent:docs/dialog.md]
verified_at: {robot_fleet: b356270}
---

# Dialogue and the LLM + behaviour tree

A person talks to **one** voice: the fleet manager. Behind that voice, a language model (LLM) reads the words, a rule-based manager shares the work, and each robot runs its goal with a behaviour tree or with its planner. This page follows one request from the first word to the last report.

!!! abstract "In this page"
    - The **LLM** is inside a robot (`robot_agent`), not inside the manager. It turns free speech into **typed goals**. The manager itself uses rules and no LLM (SOURCE: `docs/dialogue.md`).
    - The manager gives each goal to a robot. The robot runs the goal as a **declared behaviour tree** (mixed mode `bt_goal`) or, for a goal kind with no tree, with its **planner**.
    - The person can approve a **read-back**, answer a **question**, change their mind, or stop everything.
    - Since 2026-11-23, a robot's own understanding-check question reaches the person. Only a clarify of kind `confirm` (or no kind and no round) is treated as a read-back.
    - Limits are at the end. No real robot ran this dialogue path.

## The idea in plain words

Think of a hotel desk. A guest asks the desk for three things. The desk clerk does not carry anything. The clerk listens, asks a question if needed, repeats the plan, and then sends staff. Each staff member knows how to do their own job.

Here the **manager** is the desk clerk. It is the only one that speaks to the person. The **robots** are the staff. A **typed goal** is one small job with a fixed shape, for example "put the cup on the table". The goal has a type (`on`, `in`, `open`, `close`, `go`, `say`, `deliver`), an object, and places.

Two terms you need:

- A **behaviour tree** (BT) is a small plan written as data. It has nodes such as `sequence` (do these in order), `fallback` (try this, else that) and `act` (one robot step). The robot reads it and runs it.
- A **read-back** is the sentence "I plan to ... Shall I start?" The person hears the plan before any robot moves.

## One request, step by step

```mermaid
sequenceDiagram
    actor P as Person
    participant M as Manager (rules, one voice)
    participant A as Robot A (robot_agent, LLM)
    participant B as Robot B (robot_agent)

    P->>M: POST /fleet/requests "free speech"
    M-->>P: say request "I am working out a plan."
    M->>A: understand (goals_only), over WebSocket
    Note over A: LLM turns the words into typed goals
    A-->>M: question (only if unclear)
    M-->>P: say question "Robot a asks: ..."
    P->>M: POST /plans/{id}/answer
    M->>A: answer on the same socket
    A-->>M: understand event with goals
    Note over M: build the goal graph, estimate robots
    M-->>P: say readback "I plan to ... Shall I start?"
    P->>M: POST /plans/{id}/approve
    par goal g1 on robot A
        M->>A: run_goal (typed goal, client_ref)
        Note over A: declared tree (bt_goal) or planner
        A-->>M: events, then done
    and goal g2 on robot B
        M->>B: run_goal (typed goal, client_ref)
        Note over B: declared tree (bt_goal) or planner
        B-->>M: events, then done
    end
    M-->>P: say goal_started / goal_done / plan_done
    P->>M: POST /fleet/stop (any time)
    M->>A: cancel
    M->>B: cancel
```

### 1. The person speaks; the LLM makes goals

`POST /fleet/requests` with `{text, lang}` creates a plan in state `understanding`. The manager picks one robot to understand the request (`policy.understand_with`, default `first_idle`). It opens the robot's WebSocket with the option `goals_only`. The robot reads the words with its LLM and returns a list of typed goals. Nothing is planned and nothing moves (SOURCE: `docs/SPEC.md` section 5; `robot_agent` `docs/fleet_seams.md`).

If that robot fails (for example it cannot reach its model), the manager tries the next robot. Understanding moves nothing, so this is safe (SOURCE: `orchestrator._understanders`).

The robot's own understanding step has its own rules. It runs at temperature 0, so the same words give the same goals. A goal the words do not ask for can be dropped. A refusal needs a typed reason (SOURCE: `robot_agent` `docs/dialog.md`). The manager does not repeat any of this work.

### 2. The manager shares the work

The manager takes the goals and builds a graph: which goals must wait for which. It also checks which robots can take each goal. The rules are on [Assigning work](assigning-work.md). No LLM is used for this step.

### 3. Read-back and approval

The manager reads its **own** plan back. It says which goals run in parallel, on which robot, and which come after which. It names every robot that will move for real. The person then approves or rejects.

A SOURCE example of the wording, from `docs/API.md`:

> I plan to put the cup on the table in the hall on robot a and put the book on the shelf in the hall on robot b in parallel. Robot b is a real robot and will move for real. Shall I start?

The robots named in the read-back are an **estimate**. The scheduler decides at run time (SOURCE: `docs/SPEC.md` section 6b).

A robot that does not declare `real: false` is treated as real. A real robot needs approval before any motion (SOURCE: `CLAUDE.md` rule 3).

### 4. Each robot runs its goal: tree or planner

The manager sends each goal with `accept_goals`. The robot then skips its own understanding step. It does not ask again and does not read back again (SOURCE: `docs/fleet_seams.md`). It runs the goal in one of two ways:

| Way | When | What runs |
|---|---|---|
| **Declared behaviour tree** | The robot's pack declares a tree for this goal kind, and everything the tree needs exists on this robot | The tree runner ticks the nodes. Each `act` node is one step of the robot's own engine, with its own recovery ladder (retry, search, ask for help) |
| **Planner** | The goal kind has no usable tree | The robot's planner (`planner: "sage"`) plans the goal. The plan is run step by step |

In **mixed mode** (`bt_goal.mixed`, default on), one run can use both. Neighbouring goals with trees are ticked by the tree runner. Neighbouring goals without a tree are planned once by the planner, from the world as it is at that moment. If a step has no way left, the remaining goals go to the planner once (SOURCE: `robot_agent` `docs/bt_goal.md`).

With `mixed` off, the rule is "all or nothing": the trees run only when every goal has a usable tree. A robot that declares no trees behaves as before. Trees are pack data, so the manager knows nothing about them.

!!! note "Not verified"
    Whether a given robot in a recorded fleet run had trees declared is not shown in the fleet logs I read. The two-robot symbolic runs (`demos/results_symbolic/`) do not state it. I do not claim that any of them ran a tree.

### 5. The person can talk during the run

| The person does | What the manager does |
|---|---|
| Says "no" at the read-back (`POST .../reject`) | The plan becomes `stopped`. Goals are `canceled`. Nothing had moved. A changed request is a **new** request |
| Answers a robot's question (`POST .../answer`) | The answer goes back on the socket of the robot that asked |
| Says "stop" (`POST /fleet/stop`) | `cancel` goes to every robot in parallel, 5 s each. The robots stop in place. The manager says which stopped and warns about each failed cancel |
| Wants to change a goal in a running plan | There is no such call. Stop, then make a new request (see Limits) |

A question **during** a running goal is shown only with `policy.relay_run_questions: true` (default `false`). Without it, the manager does not see such questions (SOURCE: `docs/dialogue.md`).

If nobody answers a robot's question within `answer_timeout` (120 s), understanding ends and the plan is `refused` with code `unanswered` (SOURCE: `docs/dialogue.md`).

## The voice lines

Only the fleet speaks. The manager turns its own events into short sentences with templates. The words are data in `robot_fleet/voice_packs/<lang>.json`. A language without a pack speaks English. A missing key speaks nothing (SOURCE: `voice.py`).

Why one voice? Two robots that talk in one room overlap. The person cannot tell who says what (SOURCE: `docs/SPEC.md` section 6b).

`policy.robot_voice` controls what a robot's own lines do:

| Value | Meaning |
|---|---|
| `off` (default) | A robot's own `say` lines are not forwarded |
| `failures` | Only a failure line is forwarded, labelled with the robot id |
| `all` | Every line is forwarded, labelled with the robot id |

`policy.fleet_voice: false` turns the fleet's voice off. A voice that raises an error never breaks the manager (SOURCE: `orchestrator._pub`).

Each `say` event looks like this (SOURCE: `docs/API.md`):

```json
{"event": "say", "speaker": "fleet", "plan_id": "p1", "kind": "readback", "lang": "en",
 "text": "I plan to ... Shall I start?"}
```

## The understanding check and the read-back (the fix of 2026-11)

After the goals are understood, a robot may send a `clarify` event. There are two very different cases:

- The **read-back**: "I will put the glass from the kitchen counter on the living room coffee table. Is that right?" The manager ignores it. It makes its own read-back.
- A **question**: "I don't see the glass here. Where is it?" The person must answer.

Before 2026-11-23, the manager took every `clarify` after the goals for the read-back. It closed the socket. The robot's own understanding-check question ("You mentioned the green cup. What should I do there?", round 1) was lost. The robot then never asked its next question. The plan reached approval with an object that has no source (SOURCE: `docs/CHANGELOG.md`, 2026-11-23). The error was found in a recorded run of two simulated robots on the dashboard.

The rule now (SOURCE: `orchestrator._is_readback`):

| `kind` | `round` | Taken as |
|---|---|---|
| `confirm` | 1 or more | **read-back** (this is what `robot_agent` sends) |
| no kind | none or 0 | **read-back** (an older or fake robot) |
| no kind | 1 or more | **question** (the robot's understanding check) |
| any other kind (`where_source`, `which_one`, ...) | any | **question** |

In short: a read-back is kind `confirm` with round 1 or more. A question is not.

The review of the fix found that a first version, which tested only `round`, took the real read-back for a question. The final rule tests the kind first (SOURCE: `docs/CHANGELOG.md`).

### The real event shape

Both events below are from a recorded two-robot run on symbolic robots (`demos/results_symbolic/two/task_09.json`, `trace` field, run on 2026-11-21 16:42). They are the robot's `clarify` details, MEASURED:

```json
{"question": "I don't see the glass here. Where is it?", "round": 1, "kind": "where_source"}
{"question": "I will put the glass from the kitchen counter on the living room coffee table. Is that right?", "round": 1, "kind": "confirm"}
```

The first is a question. The second is the read-back. In that run the person answered ("The white glass is on the counter in the kitchen.", 2.0 s later), the manager relayed it, and the plan reached `done`.

The case that the fix handles has the same shape but **no kind**. The trace of `task_07.json` has one: `{"question": "Where should the red mug go in the end: bedroom nightstand or bedroom bed? It cannot be in two places.", "round": 1}`. That run is from before the fix. I did not check what the manager did with that event. The fix is tested with a fake robot in `tests/test_dialogue.py` (`check_ask` for the question, `readback=True` for the read-back).

!!! note "Where the run directory is"
    The task brief named `demos/results_main/`. That folder does not exist in this checkout. The runs I read are in `demos/results_symbolic/` and `demos/results_run0_startup_race/`. The symbolic robots move nothing: skills return outcomes from a declared symbolic world (SOURCE: `demos/symbolic_setup.md`).

### Timing, MEASURED from the same file

In `task_09.json` the question came 89.9 s after the request. The symbolic setup notes say the first understanding can include about 25 s of model loading (SOURCE: `demos/symbolic_setup.md`). From the person's answer (91.9 s) to the read-back took 0.01 s. These are timings of that one run. Do not read them as a typical speed.

## Who decides what

| Who | Decides | Does not decide |
|---|---|---|
| **LLM** (inside the understanding robot) | What goals the words mean. Whether a question is needed. Whether to refuse a request, with a typed reason | Which robot does a goal. When a goal starts |
| **Manager** (rules, no LLM) | Which goals wait for which. Which robot takes a goal and when. Exclusive places. What the fleet says. What happens when a goal fails | What a goal means. How a robot moves |
| **Behaviour tree** (on a robot) | The order of steps and the fallbacks inside one goal, as declared in the robot's pack | Anything for another goal or another robot |
| **Planner** (on a robot) | The steps of a goal that has no tree, and the replan when a tree has no way left | Which robot gets the goal |
| **Person** | Whether to start (approve or reject). The answers to questions. When to stop everything | How a robot does a step |

Each robot also keeps its own recovery and safety. The manager never moves a robot (SOURCE: `CLAUDE.md`, `docs/SPEC.md`).

## Honest limits

- **No real robot.** The dialogue path was not run on real or simulated robots when `docs/dialogue.md` was written ("Not run on real or simulated robots yet"). Later recorded runs used two symbolic robots and two simulated kcare robots (SOURCE: `docs/CHANGELOG.md`, `demos/`). I read only the symbolic logs.
- **The LLM is not measured here.** The manager records nothing about how well the LLM reads the words. The symbolic runs show 10 cases, with a scripted person. They are a check of the framework, not of language understanding (SOURCE: `demos/symbolic_setup.md`).
- **The tree path is not shown in a fleet log.** I did not find a fleet log that says a goal ran as a tree. Treat the tree path as described by `robot_agent` docs only.
- **One goal's change after it started.** The fleet has no call to change a running goal. A started goal is never reassigned (SOURCE: `CLAUDE.md` rule 4). A robot's own intent router, which sorts messages inside one run, is not used by the manager. I did not verify how the dashboard uses it.
- **The read-back is an estimate.** It mirrors the scheduler. The scheduler can choose a different robot at run time.
- **A scripted person.** The recorded runs use a scripted person (`demos/dialogue.py`), not a real one.
- **The read-back rule has a shape assumption.** It depends on the `kind` and `round` fields that `robot_agent` sends today. A robot that sends other fields may be read wrongly. This is not tested against such a robot.

Next: [Assigning work, conflicts and failures](assigning-work.md).
