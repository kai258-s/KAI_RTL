# Custom Device Preset Example

Device family: small streaming checksum RTL blocks.

Architectural preferences:
- Preserve user-provided top-level ports exactly.
- Use valid/ready only when the user goal explicitly includes streaming backpressure.
- Keep simple checksum blocks as a single leaf module.
- For larger checksum pipelines, decompose into input aligner, checksum core, and output formatter.

Forbidden assumptions:
- Do not add packet metadata ports unless requested.
- Do not infer a bus protocol unless requested.

Verification expectations:
- Generate deterministic vectors for reset, first transaction, back-to-back transactions, and idle cycles.
