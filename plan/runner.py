"""RTL-only planning module for KAI RTL.

The planner converts a rough user request into a concrete ``user_goal`` prompt
that the frozen ``logic_sim`` module can consume.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from logic_sim.orchestrator.config import load_config, load_env
from logic_sim.orchestrator.device_presets import (
    DEFAULT_DEVICE_KIND,
    find_non_rtl_reasons,
    normalize_device_kind,
)
from logic_sim.orchestrator.llm import LLMClient


ROOT_DIR = Path(__file__).resolve().parents[1]
LOGIC_SIM_DIR = ROOT_DIR / "logic_sim"


@dataclass
class PlanResult:
    status: str
    plan_dir: str
    goal_file: str
    report_file: str
    final_prompt: str
    device_kind: str
    warnings: list[str]
    recommended_next_action: str
    questions: list[str]

    @property
    def success(self) -> bool:
        return self.status == "passed"


def run_plan(
    user_input: str,
    *,
    device_kind: str = DEFAULT_DEVICE_KIND,
    project: str = "rtl_project",
    runs_root: str | os.PathLike[str] | None = None,
    env_roots: list[str | os.PathLike[str]] | None = None,
    mock: bool = False,
    interactive: bool = False,
    answers: list[str] | None = None,
) -> PlanResult:
    runs_root_path = Path(runs_root).resolve() if runs_root else Path.cwd().resolve() / "runs"
    plan_dir = runs_root_path / _timestamp() / "plan"
    plan_dir.mkdir(parents=True, exist_ok=True)
    report_file = plan_dir / "plan_report.json"
    goal_file = plan_dir / "user_goal.generated.txt"

    normalized_kind = normalize_device_kind(device_kind)
    original = user_input.strip()
    warnings: list[str] = []
    questions: list[str] = []
    qa_pairs: list[dict[str, str]] = []

    if not original:
        return _write_result(
            status="failed",
            plan_dir=plan_dir,
            goal_file=goal_file,
            report_file=report_file,
            final_prompt="",
            device_kind=normalized_kind,
            original_request=original,
            qa_pairs=qa_pairs,
            questions=questions,
            warnings=["No user request was provided."],
            recommended_next_action="Provide a hardware request with /plan \"...\" or run /goal <path>.",
        )

    non_rtl = find_non_rtl_reasons(original)
    if non_rtl:
        return _write_result(
            status="failed",
            plan_dir=plan_dir,
            goal_file=goal_file,
            report_file=report_file,
            final_prompt="",
            device_kind=normalized_kind,
            original_request=original,
            qa_pairs=qa_pairs,
            questions=questions,
            warnings=[f"Non-RTL indicators found: {', '.join(non_rtl)}"],
            recommended_next_action="KAI RTL only accepts RTL digital hardware requests. Rewrite the request as synthesizable digital RTL.",
        )

    if mock:
        final_prompt = _mock_final_prompt(original, normalized_kind, project)
        non_rtl_final = find_non_rtl_reasons(final_prompt)
        if non_rtl_final:
            return _write_result(
                status="failed",
                plan_dir=plan_dir,
                goal_file=goal_file,
                report_file=report_file,
                final_prompt="",
                device_kind=normalized_kind,
                original_request=original,
                qa_pairs=qa_pairs,
                questions=questions,
                warnings=[f"Generated mock prompt contained non-RTL indicators: {', '.join(non_rtl_final)}"],
                recommended_next_action="Revise the planner template so the generated goal avoids downstream RTL-only rejection keywords.",
            )
        return _write_result(
            status="passed",
            plan_dir=plan_dir,
            goal_file=goal_file,
            report_file=report_file,
            final_prompt=final_prompt,
            device_kind=_infer_kind(original, normalized_kind),
            original_request=original,
            qa_pairs=qa_pairs,
            questions=questions,
            warnings=warnings,
            recommended_next_action="Run /sim to generate RTL and run Icarus simulation.",
        )

    if env_roots:
        for root in env_roots:
            path = Path(root).resolve()
            load_env(str(path.parent if path.name == ".env" else path))
    else:
        load_env(str(Path.home() / ".kai_rtl"))
        load_env(str(Path.cwd().resolve()))
        load_env(str(ROOT_DIR))
        load_env(str(LOGIC_SIM_DIR))
    config = load_config()
    client = LLMClient(config)
    if client.is_mock():
        return _write_result(
            status="failed",
            plan_dir=plan_dir,
            goal_file=goal_file,
            report_file=report_file,
            final_prompt="",
            device_kind=normalized_kind,
            original_request=original,
            qa_pairs=qa_pairs,
            questions=questions,
            warnings=["No LLM API key/config was found."],
            recommended_next_action="Fill .env with an API key or rerun /plan --mock for a local smoke test.",
        )

    analysis = _llm_json(
        client,
        [
            {
                "role": "system",
                "content": (
                    "You are KAI RTL Plan Mode. Ask only for information needed to turn a rough request "
                    "into a synthesizable RTL digital hardware prompt. Return valid JSON."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "project": project,
                        "device_kind": normalized_kind,
                        "request": original,
                        "required_output": {
                            "questions": "0-5 concise clarification questions",
                            "inferred_device_kind": "best device kind",
                            "warnings": "short list",
                        },
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    )
    questions = [str(q).strip() for q in analysis.get("questions", []) if str(q).strip()][:5]
    warnings.extend(str(w).strip() for w in analysis.get("warnings", []) if str(w).strip())
    inferred_kind = normalize_device_kind(str(analysis.get("inferred_device_kind") or normalized_kind))

    if interactive and questions:
        print("Plan questions:")
        for question in questions:
            answer = input(f"- {question} ").strip()
            if answer:
                qa_pairs.append({"question": question, "answer": answer})
    elif answers:
        for question, answer in zip(questions, answers):
            if answer.strip():
                qa_pairs.append({"question": question, "answer": answer.strip()})

    final_obj = _llm_json(
        client,
        [
            {
                "role": "system",
                "content": (
                    "Generate a final RTL-only user_goal prompt for an RTL generation and simulation agent. "
                    "The final_prompt must avoid downstream RTL-only rejection keywords. "
                    "Use the phrase 'non-RTL physical implementation work' instead of naming physical domains. "
                    "Return valid JSON with final_prompt, device_kind, top_module, warnings."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "project": project,
                        "device_kind": inferred_kind,
                        "original_request": original,
                        "clarifications": qa_pairs,
                        "final_prompt_requirements": [
                            "state synthesizable Verilog/SystemVerilog RTL only",
                            "name the intended top module",
                            "list ports and reset/clock assumptions when known",
                            "describe functional behavior",
                            "describe verification expectations",
                            "forbid unstated constraints, vendor IP, and non-RTL physical implementation work",
                        ],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    )
    final_prompt = str(final_obj.get("final_prompt") or "").strip()
    final_kind = normalize_device_kind(str(final_obj.get("device_kind") or inferred_kind))
    warnings.extend(str(w).strip() for w in final_obj.get("warnings", []) if str(w).strip())

    if not final_prompt:
        final_prompt = _mock_final_prompt(original, final_kind, project)
        warnings.append("LLM returned an empty final_prompt; used conservative local prompt fallback.")

    non_rtl_final = find_non_rtl_reasons(final_prompt)
    if non_rtl_final:
        return _write_result(
            status="failed",
            plan_dir=plan_dir,
            goal_file=goal_file,
            report_file=report_file,
            final_prompt="",
            device_kind=final_kind,
            original_request=original,
            qa_pairs=qa_pairs,
            questions=questions,
            warnings=[f"Generated prompt contained non-RTL indicators: {', '.join(non_rtl_final)}"],
            recommended_next_action="Revise the planning request to target RTL digital hardware only.",
        )

    return _write_result(
        status="passed",
        plan_dir=plan_dir,
        goal_file=goal_file,
        report_file=report_file,
        final_prompt=final_prompt,
        device_kind=final_kind,
        original_request=original,
        qa_pairs=qa_pairs,
        questions=questions,
        warnings=warnings,
        recommended_next_action="Run /sim to generate RTL and run Icarus simulation.",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KAI RTL plan module")
    parser.add_argument("--input", default="", help="Initial rough hardware request.")
    parser.add_argument("--input-file", default="", help="Read the initial request from a text file.")
    parser.add_argument("--device-kind", default=DEFAULT_DEVICE_KIND)
    parser.add_argument("--project", default="rtl_project")
    parser.add_argument("--runs-root", default=str(Path.cwd().resolve() / "runs"))
    parser.add_argument("--env-root", action="append", default=[], help="Directory containing .env; can be repeated.")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--interactive", action="store_true", help="Ask clarification questions on stdin.")
    args = parser.parse_args(argv)

    text = args.input
    if args.input_file:
        text = Path(args.input_file).read_text(encoding="utf-8")
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read()

    result = run_plan(
        text,
        device_kind=args.device_kind,
        project=args.project,
        runs_root=args.runs_root,
        env_roots=args.env_root or None,
        mock=args.mock,
        interactive=args.interactive,
    )
    print(json.dumps({
        "status": result.status,
        "goal_file": result.goal_file,
        "report_file": result.report_file,
        "recommended_next_action": result.recommended_next_action,
    }, indent=2))
    return 0 if result.success else 1


def _write_result(
    *,
    status: str,
    plan_dir: Path,
    goal_file: Path,
    report_file: Path,
    final_prompt: str,
    device_kind: str,
    original_request: str,
    qa_pairs: list[dict[str, str]],
    questions: list[str],
    warnings: list[str],
    recommended_next_action: str,
) -> PlanResult:
    if final_prompt:
        goal_file.write_text(final_prompt.rstrip() + "\n", encoding="utf-8")
    report = {
        "status": status,
        "original_request": original_request,
        "clarifications": qa_pairs,
        "questions": questions,
        "final_prompt": final_prompt,
        "device_kind": device_kind,
        "goal_file": str(goal_file) if final_prompt else "",
        "warnings": warnings,
        "recommended_next_action": recommended_next_action,
    }
    report_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return PlanResult(
        status=status,
        plan_dir=str(plan_dir),
        goal_file=str(goal_file) if final_prompt else "",
        report_file=str(report_file),
        final_prompt=final_prompt,
        device_kind=device_kind,
        warnings=warnings,
        recommended_next_action=recommended_next_action,
        questions=questions,
    )


def _llm_json(client: LLMClient, messages: list[dict[str, str]]) -> dict[str, Any]:
    raw = client.chat(messages, require_json=True)
    return _parse_json_object(raw)


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                obj = json.loads(match.group(0))
                return obj if isinstance(obj, dict) else {}
            except json.JSONDecodeError:
                return {}
    return {}


def _mock_final_prompt(request: str, device_kind: str, project: str) -> str:
    inferred_kind = _infer_kind(request, device_kind)
    top_module = _infer_top_module(request, inferred_kind)
    return f"""Design synthesizable RTL digital hardware for project `{project}`.

Device kind: {inferred_kind}
Top module: {top_module}
Language: Verilog RTL unless SystemVerilog is explicitly required by the user.

User intent:
{request}

Required behavior:
- Implement only digital RTL logic suitable for Icarus Verilog simulation and Vivado synthesis.
- Use explicit clock/reset ports when sequential behavior is required.
- Preserve any interface names, widths, opcodes, timing, or reset behavior stated by the user.
- If a detail is not specified, choose the simplest conventional RTL behavior and document it in comments.

Verification expectations:
- Generate a self-checking testbench where practical.
- Cover reset behavior and representative functional cases.
- End simulation with `$finish`.

Forbidden assumptions:
- Do not create non-RTL physical implementation work or Vivado GUI work.
- Do not assume pins, XDC constraints, vendor IP, or external memories unless explicitly requested.
- Do not infer hidden bus protocols such as AXI unless the user explicitly asks for them.
"""


def _infer_kind(request: str, default: str) -> str:
    lowered = request.lower()
    for key in ("alu", "cpu", "datapath", "fsm", "counter", "register_file", "memory", "controller", "pipeline"):
        if key in lowered.replace("-", "_") or key.replace("_", " ") in lowered:
            return key
    return normalize_device_kind(default)


def _infer_top_module(request: str, device_kind: str) -> str:
    match = re.search(r"\btop(?:\s+module)?\s*[:=]\s*([A-Za-z_][A-Za-z0-9_]*)", request, re.IGNORECASE)
    if match:
        return match.group(1)
    match = re.search(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_]*)", request, re.IGNORECASE)
    if match:
        return match.group(1)
    return f"top_{normalize_device_kind(device_kind)}"


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%fZ")


if __name__ == "__main__":
    raise SystemExit(main())
