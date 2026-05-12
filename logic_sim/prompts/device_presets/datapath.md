# datapath

Datapath RTL preset.

Guidance:
- Focus on data movement, arithmetic transforms, muxing, pipeline registers, and format conversion requested by the user.
- Decompose medium/large datapaths into meaningful stages only when the user goal implies separate stages or shared sub-blocks.
- Preserve boundary port names and widths exactly.
- Add valid/ready only if streaming/backpressure is explicitly required by the user goal, custom preset, or design profile.
- Keep latency shallow unless an explicit pipeline budget is given.
