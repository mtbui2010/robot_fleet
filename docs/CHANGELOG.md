# Changelog

## 2026-11-22
- Makefile: `make install`, `make run` (includes `make terminate`), `make terminate`, `status`, `logs`, `test`, `ci`; `.gitignore` (.venv, run/, env.local.mk, fleet.yaml); `fleet.yaml` and `env.local.mk` are machine specific and not committed.
- `per_robot_objects` (top-level key of fleet.yaml, default `[]`): goals on an object that exists once per robot are independent and not sticky to one robot. Needed to run the same object type on two separate wall sections in parallel (PEX case study, pex_case round 5). Defaults unchanged. Tests: `tests/test_per_robot_objects.py`.
- `policy.relay_run_questions` (default false): a robot's question during a running goal is relayed to the person and the answer goes back on the goal's socket (`HttpSpoke.answer_run`, `FakeSpoke(run_ask=...)`). Defaults unchanged. Tests: `tests/test_run_questions.py`.
