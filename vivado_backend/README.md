# Vivado Backend

Vivado Backend consumes a successful `logic_sim` run directory and creates a
Vivado 2017.4 project using a conservative Tcl project flow. It does not modify
`logic_sim/`.

## Command

```bash
python -m vivado_backend \
  --logic-sim-run-dir runs/<timestamp>/logic_sim \
  --vivado-target-file vivado_backend/vivado_target.example.md
```

Optional:

```bash
python -m vivado_backend \
  --logic-sim-run-dir runs/<timestamp>/logic_sim \
  --vivado-target-file my_vivado_target.md \
  --vivado-bin "C:/Xilinx/Vivado/2017.4/bin/vivado.bat" \
  --flow auto
```

`--flow` can be `auto`, `sim`, `synth`, `impl`, or `bitstream`.

## Input

Required logic-sim files:

- `hdl_bundle.v`
- `tb_top.v`

Required target field:

- `Part: <vivado part name>`

Useful target fields:

- `RTL top: <module>`
- `Testbench top: <module>`
- `XDC files:` list
- `Run behavioral simulation: yes|no`
- `Run synthesis: yes|no|auto`
- `Run implementation: yes|no|auto`
- `Generate bitstream: yes|no`
- `Check ILA: yes|no`
- `Insert ILA: yes|no`
- `ILA clock: <hierarchical net>`
- `Probe signals:` list

## Output

```text
runs/<timestamp>/vivado/
  run_vivado.tcl
  vivado.log
  vivado.jou
  vivado_console.log
  project/
  reports/
  backend_report.json
```

The generated Tcl uses Vivado 2017.4-compatible commands such as
`create_project`, `add_files`, `set_property top`, `update_compile_order`,
`launch_simulation`, `launch_runs`, and `wait_on_run`.

No XDC means implementation and bitstream are skipped. Bitstream is generated
only when `Generate bitstream: yes` is explicit.
