# controller

Control logic RTL preset.

Guidance:
- Use shallow decomposition for simple control blocks.
- Decompose larger controllers only when separate FSMs, decoders, arbiters, or datapath-control boundaries are clear.
- Preserve all command/status semantics and timing assumptions from the user goal.
- Make default output values explicit to avoid latches.
- Do not introduce datapath arithmetic modules unless the user goal requires them.
