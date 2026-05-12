"""KAI RTL v1: a small Claude Code-style terminal shell for the RTL stack."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from kai_rtl import __version__
from logic_sim import run_logic_sim
from plan import run_plan
from vivado_backend import run_vivado_backend
from vivado_backend.runner import parse_target_md


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
ROOT_DIR = Path(os.getenv("KAI_RTL_PROJECT_ROOT", Path.cwd())).resolve()
PROJECT_CONFIG_DIR = ROOT_DIR / ".kai_rtl"
SESSION_FILE = PROJECT_CONFIG_DIR / "session.json"
LEGACY_SESSION_FILE = ROOT_DIR / ".kai_rtl_session.json"
GLOBAL_CONFIG_DIR = Path.home() / ".kai_rtl"
DEFAULT_VIVADO_BIN = Path(r"C:\Xilinx\Vivado\2017.4\bin\vivado.bat")
ENV_KEY_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
MANAGED_ENV_KEYS = (
    "LLM_PROVIDER",
    "LLM_API_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TEMPERATURE",
    "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
)
PIPELINE = (
    "Goal Parse",
    "RTL Generate",
    "Iverilog Compile",
    "Iverilog Simulation",
    "Vivado Project",
    "Vivado Simulation",
    "Synthesis",
    "Implementation",
    "ILA Check",
    "Bitstream",
)
COMMAND_CATALOG = (
    ("/new [project] [device_kind] [goal_file] [target_file]", "Create or reset the current session."),
    ("/mode plan|edit", "Switch between planning and direct edit mode."),
    ("/tab", "Toggle plan/edit mode; stable fallback for Shift+Tab."),
    ("/plan [--mock] [rough hardware request]", "Turn a natural-language RTL request into a logic_sim goal."),
    ("/goal <path>", "Select an existing user goal file."),
    ("/kind <device_kind>", "Set the hardware preset, such as alu, cpu, fsm, counter, or generic_rtl."),
    ("/target <vivado_target.md>", "Select the Vivado target file."),
    ("/api status", "Show provider, model, API URL, and masked key status."),
    ("/api set [--global|--project] deepseek <key> [model]", "Configure DeepSeek, defaulting to deepseek-v4-pro."),
    ("/api set [--global|--project] openai <key> [model]", "Configure an OpenAI-compatible API key."),
    ("/api set [--global|--project] custom <provider> <api_url> <model> <key>", "Configure a custom endpoint."),
    ("/api clear [--global|--project]", "Remove local API settings from the global or project .env file."),
    ("/logic-run <runs/.../logic_sim>", "Attach an existing logic_sim run directory."),
    ("/sim [--mock]", "Run RTL generation, Icarus compile, and Icarus simulation."),
    ("/vivado [--flow auto|sim|synth|impl|bitstream]", "Run the Vivado 2017.4 backend."),
    ("/status", "Show compact session state."),
    ("/status --all", "Show compact state plus the full historical pipeline."),
    ("/report", "Summarize plan, simulation, and Vivado reports."),
    ("/open-vivado [--vivado-bin <path>]", "Open the generated Vivado project in GUI mode."),
    ("/commands [query]", "Open the command palette or filter commands by text."),
    ("/cmd [query], /? [query], /palette [query]", "Aliases for /commands."),
    ("/help", "Show command help."),
    ("/exit", "Exit KAI RTL."),
)


@dataclass
class SessionState:
    project: str = "rtl_project"
    device_kind: str = "generic_rtl"
    goal_file: str = ""
    target_file: str = ""
    latest_logic_sim_run: str = ""
    latest_vivado_run: str = ""
    latest_backend_report: str = ""
    latest_plan_run: str = ""
    latest_plan_goal: str = ""
    mode: str = "edit"
    last_task_name: str = ""
    last_task_steps: list[dict[str, str]] = field(default_factory=list)
    last_result_summary: str = ""
    pipeline: dict[str, str] = field(default_factory=lambda: {name: "pending" for name in PIPELINE})


class KaiRtlShell:
    def __init__(self, state: SessionState, *, mock_default: bool = False):
        self.state = state
        self.mock_default = mock_default
        self.running = True
        self.commands: dict[str, Callable[[list[str]], None]] = {
            "/new": self.cmd_new,
            "/goal": self.cmd_goal,
            "/kind": self.cmd_kind,
            "/target": self.cmd_target,
            "/api": self.cmd_api,
            "/logic-run": self.cmd_logic_run,
            "/plan": self.cmd_plan,
            "/mode": self.cmd_mode,
            "/tab": self.cmd_tab,
            "/sim": self.cmd_sim,
            "/vivado": self.cmd_vivado,
            "/status": self.cmd_status,
            "/report": self.cmd_report,
            "/open-vivado": self.cmd_open_vivado,
            "/commands": self.cmd_commands,
            "/cmd": self.cmd_commands,
            "/?": self.cmd_commands,
            "/palette": self.cmd_commands,
            "/help": self.cmd_help,
            "/exit": self.cmd_exit,
            "/quit": self.cmd_exit,
        }

    def loop(self) -> int:
        self.render_home()
        while self.running:
            try:
                raw = self.read_prompt().strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if raw:
                self.dispatch(raw)
        save_session(self.state)
        return 0

    def read_prompt(self) -> str:
        prompt = f"KAI RTL [{self.state.mode}] > "
        if os.name == "nt" and sys.stdin.isatty():
            return self.read_prompt_windows(prompt)
        return input(prompt)

    def read_prompt_windows(self, prompt: str) -> str:
        import msvcrt

        buffer: list[str] = []
        print(prompt, end="", flush=True)
        while True:
            char = msvcrt.getwch()
            if char in {"\r", "\n"}:
                print()
                return "".join(buffer)
            if char == "\x03":
                raise KeyboardInterrupt
            if char == "\x04":
                raise EOFError
            if char == "\x10":
                print()
                print_command_palette()
                print(prompt + "".join(buffer), end="", flush=True)
                continue
            if char in {"\x00", "\xe0"}:
                msvcrt.getwch()
                continue
            if char in {"\b", "\x7f"}:
                if buffer:
                    buffer.pop()
                    print("\b \b", end="", flush=True)
                continue
            if char >= " ":
                buffer.append(char)
                print(char, end="", flush=True)

    def run_commands(self, commands: list[str]) -> int:
        for command in commands:
            if not self.running:
                break
            print(f"KAI RTL [{self.state.mode}] > {command}")
            self.dispatch(command)
        save_session(self.state)
        return 0

    def dispatch(self, raw: str) -> None:
        if self.state.mode == "plan" and not raw.startswith("/"):
            self.cmd_plan([raw])
            return
        try:
            parts = shlex.split(raw, posix=False)
        except ValueError as exc:
            print(f"Parse error: {exc}")
            return
        if not parts:
            return
        command, args = parts[0], parts[1:]
        handler = self.commands.get(command)
        if not handler:
            print(f"Unknown command: {command}")
            print("Run /help to see available commands.")
            return
        handler(args)

    def cmd_new(self, args: list[str]) -> None:
        self.state.project = ask_or_keep("Project", self.state.project, args, 0)
        self.state.device_kind = ask_or_keep("Device kind", self.state.device_kind, args, 1)
        self.state.goal_file = ask_or_keep("Goal file", self.state.goal_file, args, 2)
        self.state.target_file = ask_or_keep("Vivado target file", self.state.target_file, args, 3)
        self.state.latest_logic_sim_run = ""
        self.state.latest_vivado_run = ""
        self.state.latest_backend_report = ""
        self.state.latest_plan_run = ""
        self.state.latest_plan_goal = ""
        self.state.pipeline = {name: "pending" for name in PIPELINE}
        self.clear_task("Session reset")
        save_session(self.state)
        print("Project session updated.")
        self.render_home()

    def cmd_goal(self, args: list[str]) -> None:
        if not args:
            print(f"Goal file: {self.state.goal_file or '(unset)'}")
            return
        path = self.resolve_path(strip_quotes(args[0]))
        if not path.exists():
            print(f"Goal file not found: {path}")
            return
        self.state.goal_file = relpath(path)
        self.state.pipeline["Goal Parse"] = "passed"
        self.set_task("Goal Selection", [("Validate goal file", "passed")], f"Goal set: {self.state.goal_file}")
        save_session(self.state)
        print(f"Goal file set: {self.state.goal_file}")

    def cmd_kind(self, args: list[str]) -> None:
        if not args:
            print(f"Device kind: {self.state.device_kind}")
            return
        self.state.device_kind = strip_quotes(args[0])
        save_session(self.state)
        print(f"Device kind set: {self.state.device_kind}")

    def cmd_target(self, args: list[str]) -> None:
        if not args:
            print(f"Vivado target: {self.state.target_file or '(unset)'}")
            return
        path = self.resolve_path(strip_quotes(args[0]))
        if not path.exists():
            print(f"Vivado target file not found: {path}")
            return
        self.state.target_file = relpath(path)
        save_session(self.state)
        print(f"Vivado target set: {self.state.target_file}")

    def cmd_api(self, args: list[str]) -> None:
        action = strip_quotes(args[0]).lower() if args else "status"
        if action in {"status", "show"}:
            print_api_status()
            return
        if action == "help":
            print_api_help()
            return
        if action == "clear":
            scope, _ = api_scope(args[1:])
            update_env_file({}, remove=MANAGED_ENV_KEYS, path=env_file_path(scope))
            self.set_task("API Setup", [("Clear .env keys", "passed")], "API config cleared")
            save_session(self.state)
            print(f"API config cleared from {display_path(env_file_path(scope))}.")
            print("Next: run /api set deepseek <key> or use /sim --mock.")
            return
        if action != "set":
            print_api_help()
            return
        if len(args) < 3:
            print_api_help()
            return

        scope, remaining = api_scope(args[1:])
        if len(remaining) < 2:
            print_api_help()
            return
        provider = strip_quotes(remaining[0]).lower()
        if provider == "deepseek":
            key = strip_quotes(remaining[1])
            model = strip_quotes(remaining[2]) if len(remaining) > 2 else "deepseek-v4-pro"
            if not validate_api_value(key, "API key"):
                return
            update_env_file(
                {
                    "LLM_PROVIDER": "deepseek",
                    "LLM_API_URL": "https://api.deepseek.com",
                    "LLM_MODEL": model,
                    "LLM_API_KEY": key,
                    "DEEPSEEK_API_KEY": key,
                },
                path=env_file_path(scope),
            )
            self.set_task("API Setup", [("Write .env", "passed"), ("Select DeepSeek", "passed")], "DeepSeek API configured")
            save_session(self.state)
            print("API configured: deepseek")
            print(f"Model: {model}")
            print(f"Key: {mask_secret(key)}")
            print(f"Env file: {display_path(env_file_path(scope))}")
            print("DeepSeek calls use the backend's strongest thinking mode.")
            return

        if provider == "openai":
            key = strip_quotes(remaining[1])
            model = strip_quotes(remaining[2]) if len(remaining) > 2 else "gpt-4o"
            if not validate_api_value(key, "API key"):
                return
            update_env_file(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_API_URL": "https://api.openai.com/v1",
                    "LLM_MODEL": model,
                    "LLM_API_KEY": key,
                    "OPENAI_API_KEY": key,
                },
                path=env_file_path(scope),
            )
            self.set_task("API Setup", [("Write .env", "passed"), ("Select OpenAI", "passed")], "OpenAI API configured")
            save_session(self.state)
            print("API configured: openai")
            print(f"Model: {model}")
            print(f"Key: {mask_secret(key)}")
            print(f"Env file: {display_path(env_file_path(scope))}")
            return

        if provider == "custom":
            if len(remaining) < 5:
                print("Usage: /api set [--global|--project] custom <provider> <api_url> <model> <key>")
                return
            custom_provider = strip_quotes(remaining[1])
            api_url = strip_quotes(remaining[2])
            model = strip_quotes(remaining[3])
            key = strip_quotes(remaining[4])
            for value, label in ((custom_provider, "provider"), (api_url, "API URL"), (model, "model"), (key, "API key")):
                if not validate_api_value(value, label):
                    return
            update_env_file(
                {
                    "LLM_PROVIDER": custom_provider,
                    "LLM_API_URL": api_url,
                    "LLM_MODEL": model,
                    "LLM_API_KEY": key,
                },
                path=env_file_path(scope),
            )
            self.set_task("API Setup", [("Write .env", "passed"), ("Select custom provider", "passed")], "Custom API configured")
            save_session(self.state)
            print(f"API configured: {custom_provider}")
            print(f"URL: {api_url}")
            print(f"Model: {model}")
            print(f"Key: {mask_secret(key)}")
            print(f"Env file: {display_path(env_file_path(scope))}")
            return

        print("Provider must be deepseek, openai, or custom.")
        print_api_help()

    def cmd_logic_run(self, args: list[str]) -> None:
        if not args:
            print(f"Logic-sim run: {self.state.latest_logic_sim_run or '(unset)'}")
            return
        path = self.resolve_path(strip_quotes(args[0]))
        missing = [name for name in ("hdl_bundle.v", "tb_top.v") if not (path / name).exists()]
        if missing:
            print(f"Not a valid logic_sim run directory: {path}")
            print("Missing: " + ", ".join(missing))
            return
        self.state.latest_logic_sim_run = relpath(path)
        for name in ("Goal Parse", "RTL Generate", "Iverilog Compile", "Iverilog Simulation"):
            self.state.pipeline[name] = "passed"
        self.set_task(
            "Logic Run Selection",
            [
                ("Check hdl_bundle.v", "passed"),
                ("Check tb_top.v", "passed"),
            ],
            f"Logic-sim run set: {self.state.latest_logic_sim_run}",
        )
        save_session(self.state)
        print(f"Logic-sim run set: {self.state.latest_logic_sim_run}")

    def cmd_plan(self, args: list[str]) -> None:
        mock = self.mock_default or "--mock" in args
        filtered = [arg for arg in args if arg != "--mock"]
        initial = " ".join(strip_quotes(arg) for arg in filtered).strip()
        if not initial:
            initial = input("Describe the RTL hardware you want to build: ").strip()
        self.set_task(
            "Planning",
            [
                ("Collect request", "pending"),
                ("Clarify RTL requirements", "pending"),
                ("Generate logic_sim goal", "pending"),
                ("Validate RTL-only scope", "pending"),
            ],
            "Planning in progress",
        )
        print_task(self.state.last_task_name, self.state.last_task_steps)

        apply_runtime_env()
        result = run_plan(
            initial,
            device_kind=self.state.device_kind,
            project=self.state.project,
            runs_root=ROOT_DIR / "runs",
            env_roots=runtime_env_roots(),
            mock=mock,
            interactive=not mock,
        )
        if result.success:
            self.state.latest_plan_run = relpath(Path(result.plan_dir))
            self.state.latest_plan_goal = relpath(Path(result.goal_file))
            self.state.goal_file = self.state.latest_plan_goal
            self.state.device_kind = result.device_kind
            self.state.mode = "edit"
            self.state.pipeline["Goal Parse"] = "passed"
            self.set_task(
                "Planning",
                [
                    ("Collect request", "passed"),
                    ("Clarify RTL requirements", "passed" if result.questions else "skipped"),
                    ("Generate logic_sim goal", "passed"),
                    ("Validate RTL-only scope", "passed"),
                ],
                f"Plan generated: {self.state.goal_file}",
            )
            save_session(self.state)
            print_task(self.state.last_task_name, self.state.last_task_steps)
            print()
            print("Result: PASS")
            print()
            print("Generated goal:")
            print(f"  {self.state.goal_file}")
            print()
            print("Next:")
            print("- Run /sim to generate RTL and run Icarus simulation")
            print("- Run /status to inspect the current session")
            return

        self.set_task(
            "Planning",
            [
                ("Collect request", "passed" if initial else "failed"),
                ("Clarify RTL requirements", "failed"),
                ("Generate logic_sim goal", "failed"),
                ("Validate RTL-only scope", "failed"),
            ],
            result.recommended_next_action,
        )
        save_session(self.state)
        print_task(self.state.last_task_name, self.state.last_task_steps)
        print()
        print("Result: FAIL")
        for warning in result.warnings:
            print(f"Warning: {warning}")
        print()
        print("Recommended:")
        print(f"  {result.recommended_next_action}")

    def cmd_mode(self, args: list[str]) -> None:
        if not args:
            print(f"Mode: {self.state.mode}")
            return
        mode = strip_quotes(args[0]).lower()
        if mode not in {"plan", "edit"}:
            print("Mode must be 'plan' or 'edit'.")
            return
        self.state.mode = mode
        save_session(self.state)
        print(f"Mode: {self.state.mode}")

    def cmd_tab(self, args: list[str]) -> None:
        self.state.mode = "plan" if self.state.mode == "edit" else "edit"
        save_session(self.state)
        print(f"Mode: {self.state.mode}")

    def cmd_sim(self, args: list[str]) -> None:
        mock = self.mock_default or "--mock" in args
        goal_path = self.resolve_path(self.state.goal_file) if self.state.goal_file else None
        self.set_task(
            "Logic Simulation",
            [
                ("Prepare goal", "pending"),
                ("Generate RTL", "pending"),
                ("Iverilog compile", "pending"),
                ("Iverilog simulation", "pending"),
            ],
            "Logic simulation in progress",
        )
        if not goal_path or not goal_path.exists():
            self.mark_logic_failed()
            self.set_task(
                "Logic Simulation",
                [
                    ("Prepare goal", "failed"),
                    ("Generate RTL", "skipped"),
                    ("Iverilog compile", "skipped"),
                    ("Iverilog simulation", "skipped"),
                ],
                "Missing goal. Run /plan or /goal <path> first.",
            )
            save_session(self.state)
            print_task(self.state.last_task_name, self.state.last_task_steps)
            print()
            print("Result: FAIL")
            print("Goal file is missing. Run /plan or /goal <path> first.")
            return

        print_task(self.state.last_task_name, self.state.last_task_steps)
        apply_runtime_env()
        result = run_logic_sim(
            [
                *(["--mock"] if mock else []),
                "--repo-root",
                str(PACKAGE_ROOT / "logic_sim"),
                "--runs-root",
                str(ROOT_DIR / "runs"),
                "--device-kind",
                self.state.device_kind,
                "--user-goal-file",
                str(goal_path),
                "--no-progress",
            ],
            cwd=str(PACKAGE_ROOT),
        )

        if result.success and result.output_dir:
            run_dir = Path(result.output_dir).resolve()
            self.state.latest_logic_sim_run = relpath(run_dir)
            for name in ("Goal Parse", "RTL Generate", "Iverilog Compile", "Iverilog Simulation"):
                self.state.pipeline[name] = "passed"
            self.set_task(
                "Logic Simulation",
                [
                    ("Prepare goal", "passed"),
                    ("Generate RTL", "passed"),
                    ("Iverilog compile", "passed"),
                    ("Iverilog simulation", "passed"),
                ],
                "Logic simulation passed",
            )
            save_session(self.state)
            print_task(self.state.last_task_name, self.state.last_task_steps)
            print()
            print("Result: PASS")
            print()
            print("Outputs:")
            print(f"  HDL: {self.state.latest_logic_sim_run}/hdl_bundle.v")
            print(f"  TB:  {self.state.latest_logic_sim_run}/tb_top.v")
            print(f"  Log: {self.state.latest_logic_sim_run}/simulation.log")
            print()
            print("Next:")
            print("- Run /vivado to create a Vivado project")
            print("- Run /report to inspect logs")
            return

        self.mark_logic_failed()
        self.set_task(
            "Logic Simulation",
            [
                ("Prepare goal", "passed"),
                ("Generate RTL", "failed"),
                ("Iverilog compile", "failed"),
                ("Iverilog simulation", "failed"),
            ],
            "Logic simulation failed",
        )
        save_session(self.state)
        print_task(self.state.last_task_name, self.state.last_task_steps)
        print()
        print("Result: FAIL")
        print_tail(result.stdout + "\n" + result.stderr)

    def cmd_vivado(self, args: list[str]) -> None:
        logic_dir = self.resolve_path(self.state.latest_logic_sim_run) if self.state.latest_logic_sim_run else None
        target_file = self.resolve_path(self.state.target_file) if self.state.target_file else None
        flow = option_value(args, "--flow", "auto")
        self.set_task(
            "Vivado Backend",
            [
                ("Create Vivado project", "pending"),
                ("Vivado behavioral simulation", "pending"),
                ("Synthesis", "pending"),
                ("Implementation", "pending"),
                ("ILA check", "pending"),
                ("Bitstream", "pending"),
            ],
            "Vivado backend in progress",
        )

        if not logic_dir or not logic_dir.exists():
            self.state.pipeline["Vivado Project"] = "failed"
            self.set_task("Vivado Backend", [("Create Vivado project", "failed")], "No logic_sim run selected.")
            save_session(self.state)
            print_task(self.state.last_task_name, self.state.last_task_steps)
            print()
            print("Result: FAIL")
            print("No logic_sim run selected. Run /sim or /logic-run <path> first.")
            return
        if not target_file or not target_file.exists():
            self.state.pipeline["Vivado Project"] = "failed"
            self.set_task("Vivado Backend", [("Create Vivado project", "failed")], "Vivado target is missing.")
            save_session(self.state)
            print_task(self.state.last_task_name, self.state.last_task_steps)
            print()
            print("Result: FAIL")
            print("Vivado target is missing. Run /target <path> first.")
            return

        print_task(self.state.last_task_name, self.state.last_task_steps)
        report = run_vivado_backend(logic_dir, target_file, flow=flow)
        self.state.latest_backend_report = relpath(Path(report["backend_report_path"]))
        self.state.latest_vivado_run = relpath(Path(report["vivado_output_dir"]))
        self.apply_vivado_report(report)
        self.set_task(
            "Vivado Backend",
            [
                ("Create Vivado project", self.state.pipeline.get("Vivado Project", "pending")),
                ("Vivado behavioral simulation", self.state.pipeline.get("Vivado Simulation", "pending")),
                ("Synthesis", self.state.pipeline.get("Synthesis", "pending")),
                ("Implementation", self.state.pipeline.get("Implementation", "pending")),
                ("ILA check", self.state.pipeline.get("ILA Check", "pending")),
                ("Bitstream", self.state.pipeline.get("Bitstream", "pending")),
            ],
            report.get("recommended_agent_action", "Vivado backend finished."),
        )
        save_session(self.state)

        print_task(self.state.last_task_name, self.state.last_task_steps)
        print()
        print("Result: " + ("PASS" if report.get("status") == "passed" else "FAIL"))
        print()
        xpr = self.find_latest_xpr()
        if xpr:
            print("Vivado project:")
            print(f"  {relpath(xpr)}")
            print()
        print("Next:")
        print("- Run /open-vivado to open the project in Vivado GUI")
        print("- Run /report to view backend_report.json summary")
        if report.get("recommended_agent_action"):
            print()
            print("Recommended:")
            print(f"  {report['recommended_agent_action']}")

    def cmd_status(self, args: list[str]) -> None:
        self.render_status(show_all="--all" in args, show_task=False)

    def cmd_report(self, args: list[str]) -> None:
        sim_log = self.resolve_path(self.state.latest_logic_sim_run) / "simulation.log" if self.state.latest_logic_sim_run else None
        backend_report = self.resolve_path(self.state.latest_backend_report) if self.state.latest_backend_report else self.discover_backend_report()
        plan_report = self.resolve_path(self.state.latest_plan_run) / "plan_report.json" if self.state.latest_plan_run else None
        shown = False
        if plan_report and plan_report.exists():
            shown = True
            report = json.loads(plan_report.read_text(encoding="utf-8"))
            print("Plan report:")
            print(f"  Status: {report.get('status', 'unknown')}")
            print(f"  Goal: {relpath(Path(report.get('goal_file') or self.resolve_path(self.state.goal_file)))}")
            if report.get("recommended_next_action"):
                print(f"  Next: {report['recommended_next_action']}")
            print()
        if sim_log and sim_log.exists():
            shown = True
            print("Logic simulation log:")
            print_tail(sim_log.read_text(encoding="utf-8", errors="replace"), max_lines=8)
            print()
        if backend_report and backend_report.exists():
            shown = True
            report = json.loads(backend_report.read_text(encoding="utf-8"))
            print("Vivado backend report:")
            print(f"  Status: {report.get('status', 'unknown')}")
            for stage, info in report.get("stages", {}).items():
                print(f"  {stage}: {info.get('status')} - {info.get('message', '')}")
            errors = report.get("errors") or []
            if errors:
                print()
                label = "Errors:" if report.get("status") == "failed" else "Warnings / diagnostics:"
                print(label)
                for item in errors[:6]:
                    print(f"  {item}")
            if report.get("recommended_agent_action"):
                print()
                print("Recommended:")
                print(f"  {report['recommended_agent_action']}")
        if not shown:
            print("No report available yet. Run /plan, /sim, or /vivado first.")

    def cmd_open_vivado(self, args: list[str]) -> None:
        xpr = self.find_latest_xpr()
        if not xpr:
            print("No Vivado project found. Run /vivado first.")
            return
        vivado_bin = Path(option_value(args, "--vivado-bin", str(DEFAULT_VIVADO_BIN)))
        if not vivado_bin.exists():
            print(f"Vivado executable not found: {vivado_bin}")
            return
        subprocess.Popen([str(vivado_bin), "-mode", "gui", str(xpr)], cwd=str(ROOT_DIR))
        print(f"Opening Vivado project: {relpath(xpr)}")

    def cmd_commands(self, args: list[str]) -> None:
        print_command_palette(" ".join(strip_quotes(arg) for arg in args))

    def cmd_help(self, args: list[str]) -> None:
        print_command_palette()

    def cmd_exit(self, args: list[str]) -> None:
        self.running = False
        print("Bye.")

    def render_home(self) -> None:
        print_mascot()
        self.render_status(show_all=False, show_task=False)
        print("Quick start:")
        print("  /api status")
        print("  /mode plan")
        print('  /plan "describe the RTL you want"')
        print("  /sim")
        print()
        print("Shortcuts:")
        print("  Ctrl+P: command palette")
        print("  /commands <text>: search commands")
        print()

    def render_status(self, *, show_all: bool, show_task: bool = False) -> None:
        backend_report = self.discover_backend_report()
        if backend_report and backend_report.exists():
            try:
                self.apply_vivado_report(json.loads(backend_report.read_text(encoding="utf-8")))
                save_session(self.state)
            except Exception:
                pass
        info = self.project_info()
        lines = [
            "KAI RTL",
            f"Mode: {self.state.mode}",
            f"Project: {self.state.project}",
            f"Root: {ROOT_DIR}",
            f"Device: {self.state.device_kind}",
            f"Goal: {self.state.goal_file or '(unset)'}",
            f"Target: {info.get('part') or '(unset)'}",
            f"API: {api_summary()}",
            f"Last: {self.state.last_result_summary or '(none)'}",
        ]
        print_box(lines)
        print()
        if show_task and self.state.last_task_name:
            print_task(self.state.last_task_name, self.state.last_task_steps)
        if show_all:
            print()
            print("Full pipeline:")
            for name in PIPELINE:
                print(f"  [{status_symbol(self.state.pipeline.get(name, 'pending'))}] {name}")
        print()

    def project_info(self) -> dict[str, str]:
        info = {"part": "", "rtl_top": "", "tb_top": "", "xdc": ""}
        if not self.state.target_file:
            return info
        path = self.resolve_path(self.state.target_file)
        if not path.exists():
            return info
        try:
            target = parse_target_md(path)
        except Exception:
            return info
        info["part"] = target.part or ""
        info["rtl_top"] = target.rtl_top or ""
        info["tb_top"] = target.tb_top or ""
        info["xdc"] = ", ".join(relpath(p) for p in target.xdc_files)
        return info

    def apply_vivado_report(self, report: dict) -> None:
        self.state.pipeline["Vivado Project"] = "passed" if (self.resolve_path(self.state.latest_vivado_run) / "run_vivado.tcl").exists() else "failed"
        stage_map = {
            "sim": "Vivado Simulation",
            "synth": "Synthesis",
            "impl": "Implementation",
            "ila": "ILA Check",
            "bitstream": "Bitstream",
        }
        for stage, pipeline_name in stage_map.items():
            status = report.get("stages", {}).get(stage, {}).get("status", "pending")
            self.state.pipeline[pipeline_name] = pipeline_status(status)

    def set_task(self, name: str, steps: list[tuple[str, str]], summary: str) -> None:
        self.state.last_task_name = name
        self.state.last_task_steps = [{"name": step_name, "status": status} for step_name, status in steps]
        self.state.last_result_summary = summary

    def clear_task(self, summary: str) -> None:
        self.state.last_task_name = ""
        self.state.last_task_steps = []
        self.state.last_result_summary = summary

    def mark_logic_failed(self) -> None:
        for name in ("Goal Parse", "RTL Generate", "Iverilog Compile", "Iverilog Simulation"):
            self.state.pipeline[name] = "failed"

    def find_latest_xpr(self) -> Path | None:
        vivado_dir = self.discover_vivado_dir()
        if not vivado_dir:
            return None
        project_dir = vivado_dir / "project"
        if not project_dir.exists():
            return None
        matches = list(project_dir.glob("*.xpr"))
        return matches[0] if matches else None

    def discover_backend_report(self) -> Path | None:
        vivado_dir = self.discover_vivado_dir()
        if not vivado_dir:
            return None
        report = vivado_dir / "backend_report.json"
        return report if report.exists() else None

    def discover_vivado_dir(self) -> Path | None:
        if self.state.latest_vivado_run:
            path = self.resolve_path(self.state.latest_vivado_run)
            return path if path.exists() else None
        if not self.state.latest_logic_sim_run:
            return None
        logic_dir = self.resolve_path(self.state.latest_logic_sim_run)
        if logic_dir.name != "logic_sim":
            return None
        vivado_dir = logic_dir.parent / "vivado"
        if vivado_dir.exists():
            self.state.latest_vivado_run = relpath(vivado_dir)
            report = vivado_dir / "backend_report.json"
            if report.exists():
                self.state.latest_backend_report = relpath(report)
            save_session(self.state)
            return vivado_dir
        return None

    def resolve_path(self, value: str | os.PathLike[str]) -> Path:
        path = Path(value)
        return path if path.is_absolute() else (ROOT_DIR / path).resolve()


def load_session() -> SessionState:
    session_path = SESSION_FILE if SESSION_FILE.exists() else LEGACY_SESSION_FILE
    if not session_path.exists():
        return SessionState()
    try:
        data = json.loads(session_path.read_text(encoding="utf-8"))
    except Exception:
        return SessionState()
    state = SessionState()
    for key, value in data.items():
        if hasattr(state, key):
            setattr(state, key, value)
    state.pipeline = {name: state.pipeline.get(name, "pending") for name in PIPELINE}
    if state.mode not in {"plan", "edit"}:
        state.mode = "edit"
    return state


def save_session(state: SessionState) -> None:
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")


def print_mascot() -> None:
    print(
        r"""
        ____________________
       /  KAI RTL CORE      \
      |  .--------------.    |
      |  |  []      []  |    |
      |  |      __      |    |
      |  |  clk|__|rst  |    |
      |  '--------------'    |
       \___/|________|\_____/
           /_/      \_\
"""
    )


def print_command_palette(query: str = "") -> None:
    query = query.strip().lower()
    matches = [
        (usage, description)
        for usage, description in COMMAND_CATALOG
        if not query or query in usage.lower() or query in description.lower()
    ]
    title = "Command Palette"
    if query:
        title += f" - {query}"
    print(title)
    print("Type a command exactly as shown, or search with /commands <text>.")
    print()
    if not matches:
        print("  No matching commands.")
        return
    width = min(48, max(len(usage) for usage, _ in matches) + 2)
    for usage, description in matches:
        print(f"  {usage.ljust(width)} {description}")


def set_project_root(path: str | os.PathLike[str]) -> None:
    global ROOT_DIR, PROJECT_CONFIG_DIR, SESSION_FILE, LEGACY_SESSION_FILE
    ROOT_DIR = Path(path).resolve()
    PROJECT_CONFIG_DIR = ROOT_DIR / ".kai_rtl"
    SESSION_FILE = PROJECT_CONFIG_DIR / "session.json"
    LEGACY_SESSION_FILE = ROOT_DIR / ".kai_rtl_session.json"


def env_file_path(scope: str = "global") -> Path:
    override = os.getenv("KAI_RTL_ENV_FILE", "").strip()
    if override:
        path = Path(override)
        return path.resolve() if path.is_absolute() else (ROOT_DIR / path).resolve()
    if scope == "project":
        return ROOT_DIR / ".env"
    return GLOBAL_CONFIG_DIR / ".env"


def runtime_env_roots() -> list[Path]:
    override = os.getenv("KAI_RTL_ENV_FILE", "").strip()
    if override:
        return [env_file_path()]
    return [GLOBAL_CONFIG_DIR, ROOT_DIR]


def api_scope(args: list[str]) -> tuple[str, list[str]]:
    if args and strip_quotes(args[0]).lower() in {"--project", "project"}:
        return "project", args[1:]
    if args and strip_quotes(args[0]).lower() in {"--global", "global"}:
        return "global", args[1:]
    return "global", args


def read_env_file(path: Path | None = None) -> dict[str, str]:
    path = path or env_file_path()
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def update_env_file(updates: dict[str, str], *, remove: tuple[str, ...] = (), path: Path | None = None) -> None:
    path = path or env_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else [
        "# KAI RTL API configuration",
        "# Global file: ~/.kai_rtl/.env",
        "# Project override file: <project>/.env",
    ]
    remove_set = set(remove)
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        match = ENV_KEY_RE.match(line)
        if not match:
            output.append(line)
            continue
        key = match.group(1)
        if key in remove_set:
            seen.add(key)
            continue
        if key in updates:
            output.append(f"{key}={updates[key]}")
            seen.add(key)
            continue
        output.append(line)
    for key, value in updates.items():
        if key not in seen and key not in remove_set:
            output.append(f"{key}={value}")
    path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")


def effective_env() -> tuple[dict[str, str], dict[str, str]]:
    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    for root in runtime_env_roots():
        path = root if root.name == ".env" else root / ".env"
        file_values = read_env_file(path)
        for key, value in file_values.items():
            values[key] = value
            sources[key] = display_path(path)
    for key in MANAGED_ENV_KEYS:
        if os.getenv(key):
            values[key] = os.environ[key]
            sources[key] = "process environment"
    return values, sources


def apply_runtime_env() -> None:
    values, _ = effective_env()
    for key in MANAGED_ENV_KEYS:
        value = values.get(key)
        if value:
            os.environ[key] = value


def current_api_config() -> dict[str, str | bool]:
    values, sources = effective_env()
    provider = values.get("LLM_PROVIDER", "").lower()
    key_name = ""
    key = ""
    if values.get("LLM_API_KEY"):
        key_name = "LLM_API_KEY"
        key = values["LLM_API_KEY"]
        provider = provider or "custom"
    elif provider == "deepseek" and values.get("DEEPSEEK_API_KEY"):
        key_name = "DEEPSEEK_API_KEY"
        key = values["DEEPSEEK_API_KEY"]
    elif provider == "openai" and values.get("OPENAI_API_KEY"):
        key_name = "OPENAI_API_KEY"
        key = values["OPENAI_API_KEY"]
    elif values.get("OPENAI_API_KEY"):
        key_name = "OPENAI_API_KEY"
        key = values["OPENAI_API_KEY"]
        provider = provider or "openai"
    elif values.get("DEEPSEEK_API_KEY"):
        key_name = "DEEPSEEK_API_KEY"
        key = values["DEEPSEEK_API_KEY"]
        provider = provider or "deepseek"
    provider = provider or "mock"
    if provider == "deepseek":
        default_model = "deepseek-v4-pro"
        default_url = "https://api.deepseek.com"
    elif provider == "openai":
        default_model = "gpt-4o"
        default_url = "https://api.openai.com/v1"
    else:
        default_model = "mock-model"
        default_url = ""
    source = sources.get(key_name, "(none)") if key_name else "(none)"
    return {
        "provider": provider,
        "model": values.get("LLM_MODEL") or default_model,
        "api_url": values.get("LLM_API_URL") or default_url,
        "key_name": key_name,
        "key": key,
        "key_mask": mask_secret(key),
        "key_source": source,
        "configured": bool(key),
    }


def api_summary() -> str:
    info = current_api_config()
    if not info["configured"]:
        return "mock/no key"
    return f"{info['provider']} / {info['model']} ({info['key_mask']})"


def print_api_status() -> None:
    info = current_api_config()
    print("API status:")
    print(f"  Provider: {info['provider']}")
    print(f"  Model: {info['model']}")
    print(f"  URL: {info['api_url'] or '(unset)'}")
    print(f"  Key: {info['key_mask'] if info['configured'] else '(missing)'}")
    print(f"  Source: {info['key_source']}")
    print(f"  Global env: {display_path(env_file_path('global'))}")
    print(f"  Project env: {display_path(env_file_path('project'))}")
    if info["provider"] == "deepseek" and info["configured"]:
        print("  Thinking: enabled by backend for DeepSeek calls")
    if not info["configured"]:
        print()
        print("No API key is configured. Non-mock LLM stages will fall back to the mock provider.")
        print("Run: /api set deepseek <key>")


def print_api_help() -> None:
    print("API commands:")
    print("  /api status")
    print("  /api set [--global|--project] deepseek <key> [model]")
    print("  /api set [--global|--project] openai <key> [model]")
    print("  /api set [--global|--project] custom <provider> <api_url> <model> <key>")
    print("  /api clear [--global|--project]")
    print()
    print("Default writes to the global ~/.kai_rtl/.env. Project .env can override it.")
    print("Keys are only shown masked in the terminal.")


def validate_api_value(value: str, label: str) -> bool:
    if not value:
        print(f"{label} is empty.")
        return False
    if "\n" in value or "\r" in value:
        print(f"{label} cannot contain line breaks.")
        return False
    return True


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 10:
        return value[:2] + "..." + value[-2:]
    return value[:6] + "..." + value[-4:]


def print_box(lines: list[str]) -> None:
    width = min(76, max(44, max(len(line) for line in lines) + 4))
    print("+" + "-" * width + "+")
    for line in lines:
        print("| " + clip(line, width - 2).ljust(width - 2) + " |")
    print("+" + "-" * width + "+")


def print_task(name: str, steps: list[dict[str, str]]) -> None:
    print(f"Task: {name}")
    for step in steps:
        print(f"  [{status_symbol(step.get('status', 'pending'))}] {step.get('name', '')}")


def status_symbol(status: str) -> str:
    return {"passed": "x", "failed": "!", "skipped": "-", "pending": " "}.get(status, " ")


def pipeline_status(stage_status: str) -> str:
    if stage_status in {"passed", "failed", "skipped"}:
        return stage_status
    return "pending"


def print_tail(text: str, *, max_lines: int = 12) -> None:
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines[-max_lines:]:
        print(line)


def relpath(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT_DIR)).replace("\\", "/")
    except ValueError:
        return str(path.resolve())


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT_DIR)).replace("\\", "/")
    except ValueError:
        try:
            return "~/" + str(path.resolve().relative_to(Path.home())).replace("\\", "/")
        except ValueError:
            return str(path.resolve())


def ask_or_keep(label: str, current: str, args: list[str], index: int) -> str:
    if len(args) > index:
        return strip_quotes(args[index])
    value = input(f"{label} [{current}]: ").strip()
    return value or current


def option_value(args: list[str], option: str, default: str) -> str:
    if option not in args:
        return default
    index = args.index(option)
    if index + 1 >= len(args):
        return default
    return strip_quotes(args[index + 1])


def strip_quotes(value: str) -> str:
    return value.strip().strip('"').strip("'")


def clip(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    if width <= 3:
        return value[:width]
    return value[: width - 3] + "..."


def run_doctor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Check KAI RTL installation and local project environment.")
    parser.add_argument("--project-root", default=str(ROOT_DIR), help="Project directory to inspect.")
    parser.add_argument("--vivado-bin", default=str(DEFAULT_VIVADO_BIN), help="Vivado executable path.")
    args = parser.parse_args(argv)
    set_project_root(args.project_root)
    apply_runtime_env()

    checks: list[tuple[str, str, str]] = []
    checks.append(("Python", "ok", sys.version.split()[0]))
    checks.append(("Package root", "ok" if (PACKAGE_ROOT / "kai_rtl").exists() else "fail", str(PACKAGE_ROOT)))
    checks.append(("Project root", "ok", str(ROOT_DIR)))
    checks.append(("Session path", "ok", str(SESSION_FILE)))

    api = current_api_config()
    checks.append(("API", "ok" if api["configured"] else "warn", f"{api['provider']} / {api['model']}"))

    iverilog = shutil.which("iverilog")
    checks.append(("Icarus iverilog", "ok" if iverilog else "warn", iverilog or "not found on PATH"))
    vvp = shutil.which("vvp")
    checks.append(("Icarus vvp", "ok" if vvp else "warn", vvp or "not found on PATH"))

    vivado = Path(args.vivado_bin)
    if vivado.exists():
        version = vivado_version(vivado)
        status = "ok" if "2017.4" in version else "warn"
        checks.append(("Vivado", status, version))
    else:
        checks.append(("Vivado", "warn", f"not found: {vivado}"))

    print("KAI RTL doctor")
    print()
    failed = False
    for name, status, detail in checks:
        if status == "fail":
            failed = True
        marker = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}[status]
        print(f"[{marker}] {name}: {detail}")
    print()
    print("Next:")
    if not api["configured"]:
        print("  Run: kai then /api set deepseek <key>")
    if not iverilog or not vvp:
        print("  Install Icarus Verilog and make sure iverilog/vvp are on PATH.")
    print("  From any RTL project directory, run: kai")
    return 1 if failed else 0


def vivado_version(vivado: Path) -> str:
    try:
        result = subprocess.run(
            [str(vivado), "-version"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
        )
    except Exception as exc:
        return f"version check failed: {exc}"
    for line in (result.stdout or "").splitlines():
        if "Vivado" in line:
            return line.strip()
    return ((result.stdout or "").strip().splitlines() or ["version output empty"])[0]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "doctor":
        return run_doctor(argv[1:])

    parser = argparse.ArgumentParser(
        description="KAI RTL v1 terminal shell",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Shell commands:
  /plan [--mock] [rough hardware request]
  /mode plan|edit
  /tab
  /goal <path>
  /kind <device_kind>
  /target <vivado_target.md>
  /api status
  /api set [--global|--project] deepseek <key> [model]
  /api set [--global|--project] openai <key> [model]
  /api set [--global|--project] custom <provider> <api_url> <model> <key>
  /api clear [--global|--project]
  /logic-run <runs/.../logic_sim>
  /sim [--mock]
  /vivado [--flow auto|sim|synth|impl|bitstream]
  /status [--all]
  /report
  /open-vivado [--vivado-bin <path>]
  /commands [query]
  /help
  /exit

Interactive shortcut:
  Ctrl+P opens the command palette on terminals that pass the key through.

Other:
  kai doctor
""",
    )
    parser.add_argument("--project-root", default=None, help="Project directory. Defaults to current working directory.")
    parser.add_argument("--version", action="version", version=f"KAI RTL {__version__}")
    parser.add_argument("--project", default=None)
    parser.add_argument("--device-kind", default=None)
    parser.add_argument("--goal-file", default=None)
    parser.add_argument("--target-file", default=None)
    parser.add_argument("--logic-sim-run-dir", default=None)
    parser.add_argument("--command", action="append", default=[], help="Run one shell command and exit; can be repeated.")
    parser.add_argument("--mock", action="store_true", help="Default /sim and /plan to mock mode.")
    parser.add_argument("--no-session", action="store_true", help="Ignore .kai_rtl/session.json.")
    args = parser.parse_args(argv)

    if args.project_root:
        set_project_root(args.project_root)

    state = SessionState() if args.no_session else load_session()
    if args.project:
        state.project = args.project
    if args.device_kind:
        state.device_kind = args.device_kind
    if args.goal_file:
        state.goal_file = relpath((ROOT_DIR / args.goal_file).resolve() if not Path(args.goal_file).is_absolute() else Path(args.goal_file))
    if args.target_file:
        state.target_file = relpath((ROOT_DIR / args.target_file).resolve() if not Path(args.target_file).is_absolute() else Path(args.target_file))
    if args.logic_sim_run_dir:
        state.latest_logic_sim_run = relpath((ROOT_DIR / args.logic_sim_run_dir).resolve() if not Path(args.logic_sim_run_dir).is_absolute() else Path(args.logic_sim_run_dir))
        for name in ("Goal Parse", "RTL Generate", "Iverilog Compile", "Iverilog Simulation"):
            state.pipeline[name] = "passed"

    shell = KaiRtlShell(state, mock_default=args.mock)
    if args.command:
        return shell.run_commands(args.command)
    return shell.loop()


if __name__ == "__main__":
    raise SystemExit(main())
