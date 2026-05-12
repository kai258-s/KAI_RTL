# pipeline

Pipeline RTL preset.

Guidance:
- Decompose into stages only when the user goal implies meaningful stage boundaries.
- Preserve explicit latency, throughput, stall, flush, valid, ready, bubble, and reset semantics.
- Do not add valid/ready if the user only wants fixed-latency registers without backpressure.
- Ensure stage-to-stage widths and control signals match.
- Keep the number of stages within the user-specified budget.
