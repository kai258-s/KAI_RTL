# KAI RTL CLI

KAI RTL is the terminal pseudo-frontend for the RTL agent stack.

After installing the repository with `pip install -e .`, run it from any RTL
project directory:

```bash
kai
```

The current working directory becomes the project root:

```text
<project>/.kai_rtl/session.json
<project>/runs/
```

Global API config lives at:

```text
~/.kai_rtl/.env
```

Project `.env` can override the global config.

## Startup UI

The startup screen shows a compact status panel and a small KAI RTL mascot.
Task step panels are only printed while active tasks are running, such as
`/plan`, `/sim`, or `/vivado`.

## API Key

Inside the shell:

```text
/api status
/api set deepseek your-api-key
```

DeepSeek defaults to `deepseek-v4-pro`; the backend enables DeepSeek thinking
mode. To write a project-local override:

```text
/api set --project deepseek your-project-key
```

## Modes

- `edit`: run backend commands directly.
- `plan`: describe a design in natural language; KAI RTL turns it into a
  `logic_sim` goal prompt.

Switch modes:

```text
/mode plan
/mode edit
/tab
```

Command lookup:

```text
Ctrl+P
/commands
/commands sim
```

Ctrl+P opens the command palette when the terminal passes that key through.
If the terminal keeps Ctrl+P for history navigation, use `/commands <query>`.

## Commands

| Command | Purpose |
| --- | --- |
| `/new [project] [device_kind] [goal_file] [target_file]` | Create or reset session state. |
| `/mode plan` | Enter planning mode. |
| `/mode edit` | Enter edit mode. |
| `/tab` | Toggle `plan` / `edit`. |
| `/plan [--mock] [rough hardware request]` | Generate a valid RTL-only goal file. |
| `/goal <path>` | Use an existing goal file. |
| `/kind <device_kind>` | Set the hardware preset. |
| `/target <vivado_target.md>` | Use a Vivado target file. |
| `/api status` | Show API provider/model/key status. |
| `/api set [--global\|--project] deepseek <key> [model]` | Configure DeepSeek. |
| `/api set [--global\|--project] openai <key> [model]` | Configure OpenAI-compatible API. |
| `/api set [--global\|--project] custom <provider> <api_url> <model> <key>` | Configure a custom endpoint. |
| `/api clear [--global\|--project]` | Remove local API settings. |
| `/logic-run <runs/.../logic_sim>` | Attach an existing logic-sim run. |
| `/sim [--mock]` | Run RTL generation and Icarus simulation. |
| `/vivado [--flow auto\|sim\|synth\|impl\|bitstream]` | Run Vivado backend. |
| `/status` | Show compact session. |
| `/status --all` | Show the full historical pipeline. |
| `/report` | Summarize available reports and recommended action. |
| `/open-vivado [--vivado-bin <path>]` | Open generated Vivado project in GUI. |
| `/commands [query]` | Open or filter the command dictionary. |
| `/cmd [query]`, `/? [query]`, `/palette [query]` | Aliases for `/commands`. |
| `/help` | Show command help. |
| `/exit` or `/quit` | Exit. |

## Examples

LLM-backed planning and simulation:

```text
/api set deepseek your-api-key
/mode plan
/plan "8-bit ALU with add, sub, and, or, xor, flags, and testbench"
/sim
```

No-key smoke run:

```text
/plan --mock "4-bit counter"
/sim --mock
```

Vivado project flow:

```text
/target vivado_backend/vivado_target.example.md
/vivado --flow auto
/report
/open-vivado
```

KAI RTL orchestrates `plan`, `logic_sim`, and `vivado_backend`; it does not
replace Vivado waveform viewing, Hardware Manager, ILA capture, implementation
layout, or IP catalog.
