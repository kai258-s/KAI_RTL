# register_file

Register file RTL preset.

Guidance:
- Usually keep small register files as one leaf module.
- Preserve read/write port counts, address widths, data widths, reset behavior, write enables, and read-during-write semantics.
- Make synchronous versus asynchronous read behavior explicit.
- Use synthesizable memory/register-array style RTL.
- Do not add CPU-specific ports unless requested.
