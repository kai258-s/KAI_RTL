# Logic Sim Backend

`logic_sim/` is the first-stage RTL generation and Icarus simulation backend
used by KAI RTL.

It owns:

- prompt-package generation
- RTL decomposition
- RTL leaf generation
- testbench generation
- Icarus compile/run
- generated `hdl_bundle.v`, `tb_top.v`, and `simulation.log`

It outputs RTL digital hardware only. Analog, PCB, RF, mechanical, power-supply,
and transistor-level requests should be rejected before generation.

## Requirements

- Python 3.10+
- `iverilog` and `vvp` on `PATH`
- Optional LLM API key, or `--mock` for local smoke tests

## Run

Mock smoke run:

```bash
python -m logic_sim.orchestrator.run_mvp --mock --device-kind counter --user-goal-file logic_sim/user_goal.txt --runs-root runs --no-progress
```

Real LLM run:

```bash
python -m logic_sim.orchestrator.run_mvp --device-kind generic_rtl --user-goal-file logic_sim/user_goal.txt --runs-root runs --no-progress
```

Custom preset:

```bash
python -m logic_sim.orchestrator.run_mvp --device-kind generic_rtl --device-preset-file logic_sim/custom_device_preset.example.md --user-goal-file logic_sim/user_goal.txt --runs-root runs --no-progress
```

## Device Kinds

Built-in presets:

```text
generic_rtl
alu
cpu
datapath
fsm
counter
register_file
memory
controller
pipeline
```

Simple presets bias toward shallow decomposition. Larger presets may decompose
into multiple submodules.

## Design Profile

`device_kind` is a device-family preset. `design_profile` is a lower-level rule
package for project constraints such as clock/reset naming, interface policy, or
width defaults.

Priority:

```text
explicit user goal > custom preset > built-in preset > design profile > generic defaults
```

## Outputs

```text
runs/<timestamp>/logic_sim/
  hdl_bundle.v
  tb_top.v
  simulation.log
  user_goal.txt
  artifacts/
```

The Vivado backend consumes a successful `logic_sim` run directory as an
interface. Future backends should not modify `logic_sim` internals.
