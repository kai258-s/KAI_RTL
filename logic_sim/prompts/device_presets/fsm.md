# fsm

Finite state machine RTL preset.

Guidance:
- Usually keep FSM designs as a single leaf module.
- Generate synthesizable state registers and next-state/output logic.
- Use safe defaults for reset state, illegal state recovery, and output defaults.
- Preserve user-specified encoding if provided; otherwise choose a simple readable encoding.
- Avoid latch-prone partial assignments in combinational next-state/output logic.
