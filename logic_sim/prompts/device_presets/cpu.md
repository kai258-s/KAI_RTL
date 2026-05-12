# cpu

CPU or CPU-slice RTL preset.

Guidance:
- Decompose full CPUs or substantial CPU slices when useful into blocks such as fetch, decode, control, register file, ALU, branch/jump logic, load/store address generation, and writeback.
- Keep small CPU slices shallow if the user only asks for one datapath/control portion.
- Preserve the requested ISA subset, reset behavior, top-level ports, memory interface assumptions, and cycle/latency constraints.
- Do not invent caches, CSRs, interrupts, privilege modes, predictors, or bus protocols unless requested.
- Make unsupported instructions deterministic and documented in local requirements.
