# generic_rtl

General-purpose RTL digital hardware preset.

Guidance:
- Target synthesizable Verilog/SystemVerilog RTL only.
- Preserve explicit user-specified top-level ports and widths.
- Prefer shallow decomposition unless the design has clearly separable sub-blocks.
- Use a single leaf for simple combinational logic, small sequential blocks, counters, small FSMs, and simple datapath transforms.
- Decompose only when it improves clarity for larger designs, such as control plus datapath, multi-stage pipelines, CPUs, memories with controllers, or bus-facing subsystems.
- Do not introduce valid/ready, AXI, pipelining, or renamed ports unless the user goal, custom preset, or design profile explicitly asks for them.
