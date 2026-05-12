# alu

Arithmetic logic unit preset.

Guidance:
- Usually keep ALUs as one leaf module unless the user explicitly requests a large multi-unit architecture.
- Preserve the operation encoding, flags, signedness, saturation, carry/borrow, comparison, and shift behavior from the user goal.
- Prefer combinational RTL unless clocked/pipelined behavior is explicitly requested.
- Clearly define default behavior for unused or illegal opcodes if the user does not specify it.
- Do not add control handshakes unless requested.
