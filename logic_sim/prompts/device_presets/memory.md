# memory

Memory-like RTL preset.

Guidance:
- Target synthesizable RTL memories, RAMs, ROMs, FIFOs, or memory wrappers only.
- Preserve depth, width, read/write latency, enable semantics, byte enables, reset behavior, and collision policy.
- Decompose only when a controller, FIFO pointers, arbitration, or protocol wrapper is clearly required.
- Do not generate physical memory macros, PCB memories, SPICE, or vendor-specific primitives unless explicitly requested as black-box wrappers.
