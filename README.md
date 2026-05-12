# KAI RTL

KAI RTL is a Claude Code-style terminal agent for RTL digital hardware work.
It helps you plan an RTL requirement, generate synthesizable Verilog, run
Icarus logic simulation, and optionally create/run a Vivado 2017.4 project.

KAI RTL 是一个类似 Claude Code 的终端 RTL Agent。它可以把自然语言硬件需求整理成
RTL-only prompt，生成 Verilog，运行 Icarus 逻辑仿真，并把通过仿真的结果交给
Vivado 2017.4 Tcl 后端。

KAI RTL only targets RTL digital hardware. It does not generate PCB, analog,
RF, power-supply, mechanical, or transistor-level designs.

KAI RTL 只面向 RTL 数字硬件，不生成 PCB、模拟、电源、射频、机械或晶体管级设计。

## Features

- Plan mode: clarify a rough hardware idea and generate a valid `user_goal`.
- Logic simulation: generate RTL/testbench and run `iverilog`/`vvp`.
- Vivado backend: create a Vivado 2017.4 project and run sim/synth/impl flows.
- Terminal frontend: run `kai` from any project directory.
- Device presets: `generic_rtl`, `alu`, `cpu`, `datapath`, `fsm`, `counter`,
  `register_file`, `memory`, `controller`, `pipeline`.

## Requirements

- Python 3.10+
- Icarus Verilog: `iverilog` and `vvp` on `PATH`
- Optional: Vivado 2017.4 at `C:\Xilinx\Vivado\2017.4\bin\vivado.bat`
- Optional: DeepSeek or another OpenAI-compatible API key

Check your environment:

```bash
kai doctor
```

## Install

Repository URL:

```text
https://github.com/kai258-s/KAI_RTL-a-agent-for-vivado
```

### Recommended: pipx

`pipx` installs the CLI globally while keeping dependencies isolated.

```bash
python -m pip install --user pipx
python -m pipx ensurepath
```

Open a new terminal, then install directly from GitHub:

```bash
pipx install git+https://github.com/kai258-s/KAI_RTL-a-agent-for-vivado.git
kai --version
kai doctor
```

For development:

```bash
git clone https://github.com/kai258-s/KAI_RTL-a-agent-for-vivado.git
cd KAI_RTL-a-agent-for-vivado
pipx install --editable .
```

### Alternative: venv + global launcher on Windows

Use this if you want one fixed local environment and a global `kai.cmd`.

```powershell
$KaiHome = "$env:USERPROFILE\.kai-rtl"
$KaiSource = "C:\path\to\KAI_RTL-a-agent-for-vivado"
New-Item -ItemType Directory -Force $KaiHome
python -m venv "$KaiHome\.venv"
& "$KaiHome\.venv\Scripts\python.exe" -m pip install -e $KaiSource
New-Item -ItemType Directory -Force "$KaiHome\bin"
```

Create `%USERPROFILE%\.kai-rtl\bin\kai.cmd`:

```bat
@echo off
"%USERPROFILE%\.kai-rtl\.venv\Scripts\python.exe" -m kai_rtl %*
```

Add this directory to your user `PATH`:

```text
%USERPROFILE%\.kai-rtl\bin
```

Open a new terminal:

```powershell
kai --version
kai doctor
```

### Developer install

```bash
git clone https://github.com/kai258-s/KAI_RTL-a-agent-for-vivado.git
cd KAI_RTL-a-agent-for-vivado
python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -e .
kai
```

Linux/macOS:

```bash
source .venv/bin/activate
pip install -e .
kai
```

## Quick Start

Run `kai` from your own RTL project directory:

```bash
mkdir simple_decoder_lab
cd simple_decoder_lab
kai
```

Inside KAI RTL:

```text
/api set deepseek your-api-key
/mode plan
/plan "3-to-8 decoder with a self-checking testbench"
/sim
```

No-key smoke run:

```text
/plan --mock "4-bit counter"
/sim --mock
```

Vivado flow:

```text
/target vivado_target.md
/vivado --flow sim
/report
/open-vivado
```

Minimal `vivado_target.md`:

```md
# Vivado Target

Project: simple_decoder_lab
Part: xc7a35tcsg324-1
RTL Top: decoder_3to8
Sim Top: tb_top
Generate bitstream: no
```

Add `XDC: path/to/file.xdc` when you want implementation/bitstream.

## API Configuration

Recommended global setup inside KAI RTL:

```text
/api set deepseek your-deepseek-api-key
```

This writes:

```text
~/.kai_rtl/.env
```

DeepSeek defaults to `deepseek-v4-pro`; KAI RTL enables DeepSeek thinking mode
for DeepSeek calls.

Project-specific override:

```text
/api set --project deepseek your-project-specific-key
```

OpenAI-compatible setup:

```text
/api set openai your-openai-api-key
/api set custom <provider> <api_url> <model> <key>
```

Manual `.env` example:

```text
LLM_PROVIDER=deepseek
LLM_API_URL=https://api.deepseek.com
LLM_MODEL=deepseek-v4-pro
LLM_API_KEY=your-key-here
DEEPSEEK_API_KEY=your-key-here
```

Project `.env` overrides global API config. Shell environment variables override both.

## KAI RTL Commands

| Command | Purpose |
| --- | --- |
| `/new [project] [device_kind] [goal_file] [target_file]` | Create or reset the current session. |
| `/mode plan` | Enter planning mode. |
| `/mode edit` | Enter edit mode. |
| `/tab` | Toggle `plan` / `edit`; v1 replacement for Shift+Tab. |
| `/plan [--mock] [request]` | Generate a `logic_sim`-ready RTL-only goal prompt. |
| `/goal <path>` | Select an existing goal file. |
| `/kind <device_kind>` | Set a hardware preset. |
| `/target <vivado_target.md>` | Select Vivado target settings. |
| `/api status` | Show provider/model/key status without revealing the key. |
| `/api set [--global\|--project] deepseek <key> [model]` | Configure DeepSeek. |
| `/api set [--global\|--project] openai <key> [model]` | Configure OpenAI-compatible API. |
| `/api set [--global\|--project] custom <provider> <api_url> <model> <key>` | Configure a custom endpoint. |
| `/api clear [--global\|--project]` | Remove API settings. |
| `/logic-run <runs/.../logic_sim>` | Reuse an existing logic-sim output directory. |
| `/sim [--mock]` | Run RTL generation + Icarus compile/simulation. |
| `/vivado [--flow auto\|sim\|synth\|impl\|bitstream]` | Run Vivado backend on the latest logic-sim output. |
| `/status` | Show compact session state. |
| `/status --all` | Show the full historical pipeline. |
| `/report` | Summarize plan, simulation, and Vivado reports. |
| `/open-vivado [--vivado-bin <path>]` | Open the generated `.xpr` in Vivado GUI. |
| `/commands [query]` | Open or filter the command dictionary. |
| `/cmd [query]`, `/? [query]`, `/palette [query]` | Aliases for `/commands`. |
| `/help` | Show command help. |
| `/exit` or `/quit` | Exit KAI RTL. |

Interactive shortcut:

```text
Ctrl+P
```

If the terminal intercepts Ctrl+P for shell history, use `/commands <query>`.

## Outputs

KAI RTL treats the current terminal directory as the project root:

```text
<project>/
  .kai_rtl/
    session.json
  runs/
    <timestamp>/
      plan/
        user_goal.generated.txt
        plan_report.json
      logic_sim/
        hdl_bundle.v
        tb_top.v
        simulation.log
      vivado/
        run_vivado.tcl
        vivado.log
        vivado.jou
        project/
        reports/
        backend_report.json
```

These runtime folders are ignored by git.

## Direct Module Commands

Plan only:

```bash
python -m plan --mock --input "4-bit counter"
```

Logic simulation only:

```bash
python -m logic_sim.orchestrator.run_mvp --mock --device-kind alu --user-goal-file path/to/user_goal.txt --runs-root runs --no-progress
```

Vivado backend only:

```bash
python -m vivado_backend --logic-sim-run-dir runs/<timestamp>/logic_sim --vivado-target-file path/to/vivado_target.md
```

## Repository Layout

```text
kai_rtl/         terminal CLI frontend
plan/            requirement planning module
logic_sim/       RTL generation + Icarus simulation backend
vivado_backend/  Vivado 2017.4 Tcl backend
backend_common/  future shared backend utilities
frontend_api/    future API/service wrapper
```

## Notes

- KAI RTL does not replace Vivado waveform viewing, Hardware Manager, ILA capture,
  implementation layout, or IP catalog.
- Vivado backend uses conservative project-mode Tcl commands compatible with
  Vivado 2017.4.
- Non-RTL requests should be rejected before generation.
