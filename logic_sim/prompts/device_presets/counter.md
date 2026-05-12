# counter

Counter RTL preset.

Guidance:
- Usually keep counters as a single leaf module.
- Preserve width, up/down behavior, enable, load, clear, wrap, saturation, terminal count, and reset semantics from the user goal.
- Do not add extra handshakes or pipeline stages unless requested.
- Make rollover and terminal-count behavior explicit in leaf requirements.
