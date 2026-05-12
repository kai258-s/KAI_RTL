"""Conservative Vivado 2017.4 project-flow backend.

This module treats ``logic_sim`` output directories as an interface. It does
not import or mutate the frozen logic-sim package.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


DEFAULT_VIVADO_BAT = Path(r"C:\Xilinx\Vivado\2017.4\bin\vivado.bat")
STAGE_NAMES = ("sim", "synth", "impl", "bitstream", "ila")


@dataclass
class VivadoTarget:
    part: str | None = None
    project_name: str = "rtl_agent_vivado"
    rtl_top: str | None = None
    tb_top: str | None = None
    xdc_files: list[Path] = field(default_factory=list)
    run_behavioral_sim: bool = True
    run_synthesis: bool | None = None
    run_implementation: bool | None = None
    generate_bitstream: bool = False
    check_ila: bool = True
    insert_ila: bool = False
    ila_clock: str | None = None
    probe_signals: list[str] = field(default_factory=list)
    simulation_run_time: str = "10 us"
    jobs: int = 1


def parse_target_md(path: Path) -> VivadoTarget:
    """Parse the intentionally simple Markdown target file."""
    target = VivadoTarget()
    base_dir = path.parent
    current_list: str | None = None

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        heading = re.match(r"^#+\s+(.+)$", line)
        if heading:
            current_list = _section_to_list_key(heading.group(1))
            continue

        item = re.match(r"^[-*]\s+(.+)$", line)
        if item and current_list:
            _append_list_item(target, current_list, item.group(1), base_dir)
            continue

        kv = re.match(r"^(?:[-*]\s*)?([^:]+):\s*(.*)$", line)
        if not kv:
            continue

        key = _normalize_key(kv.group(1))
        value = kv.group(2).strip()
        if key in {"xdc_files", "probe_signals"} and not value:
            current_list = key
            continue

        current_list = None
        _set_target_value(target, key, value, base_dir)

    return target


def run_vivado_backend(
    logic_sim_run_dir: str | os.PathLike[str],
    vivado_target_file: str | os.PathLike[str],
    *,
    vivado_bin: str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    flow: str = "auto",
    timeout_seconds: int | None = None,
) -> dict:
    """Run the Vivado backend and return the backend report dictionary."""
    logic_dir = Path(logic_sim_run_dir).resolve()
    target_path = Path(vivado_target_file).resolve()
    if not logic_dir.exists():
        raise FileNotFoundError(f"logic_sim_run_dir does not exist: {logic_dir}")
    if not target_path.exists():
        raise FileNotFoundError(f"vivado_target_file does not exist: {target_path}")

    hdl_bundle = logic_dir / "hdl_bundle.v"
    tb_top_file = logic_dir / "tb_top.v"
    if not hdl_bundle.exists():
        raise FileNotFoundError(f"required logic-sim output missing: {hdl_bundle}")
    if not tb_top_file.exists():
        raise FileNotFoundError(f"required logic-sim output missing: {tb_top_file}")

    target = parse_target_md(target_path)
    target.rtl_top = target.rtl_top or detect_rtl_top(hdl_bundle)
    target.tb_top = target.tb_top or detect_tb_top(tb_top_file)
    _apply_flow_override(target, flow)

    vivado_dir = _resolve_output_dir(logic_dir, output_dir)
    reports_dir = vivado_dir / "reports"
    project_dir = vivado_dir / "project"
    shadow_dir = vivado_dir / "source_shadow"
    reports_dir.mkdir(parents=True, exist_ok=True)
    project_dir.mkdir(parents=True, exist_ok=True)
    shadow_dir.mkdir(parents=True, exist_ok=True)

    vivado_exe = resolve_vivado_bin(vivado_bin)
    report = _base_report(logic_dir, vivado_dir, project_dir, vivado_exe, target)

    if not target.part:
        _fail_without_running(report, reports_dir, "Vivado Part is required; refusing to guess the FPGA device.")
        return _write_report(vivado_dir, report)
    if not target.tb_top and target.run_behavioral_sim:
        _fail_without_running(report, reports_dir, "Testbench top could not be detected; set 'Testbench top:' in vivado_target.md.")
        return _write_report(vivado_dir, report)
    if _should_run_synth(target) and not target.rtl_top:
        _fail_without_running(report, reports_dir, "RTL top could not be detected; set 'RTL top:' in vivado_target.md.")
        return _write_report(vivado_dir, report)
    if target.insert_ila and not target.probe_signals:
        _fail_without_running(report, reports_dir, "Insert ILA was requested, but no probe signals were listed.")
        return _write_report(vivado_dir, report)
    if target.insert_ila and not target.ila_clock:
        _fail_without_running(report, reports_dir, "Insert ILA requires 'ILA clock:' in vivado_target.md.")
        return _write_report(vivado_dir, report)

    missing_xdc = [str(p) for p in target.xdc_files if not p.exists()]
    if missing_xdc:
        _fail_without_running(report, reports_dir, "XDC file(s) not found: " + ", ".join(missing_xdc))
        return _write_report(vivado_dir, report)

    if not vivado_exe:
        _fail_without_running(report, reports_dir, "Vivado executable not found. Pass --vivado-bin or install Vivado 2017.4.")
        return _write_report(vivado_dir, report)

    report["vivado_version"] = get_vivado_version(vivado_exe)
    shadow_hdl = shadow_dir / "hdl_bundle.v"
    shadow_tb = shadow_dir / "tb_top.v"
    shutil.copy2(hdl_bundle, shadow_hdl)
    shutil.copy2(tb_top_file, shadow_tb)
    tcl_path = vivado_dir / "run_vivado.tcl"
    tcl_path.write_text(generate_tcl(target, logic_dir, shadow_hdl, shadow_tb, project_dir, reports_dir), encoding="utf-8")

    cmd = [
        str(vivado_exe),
        "-mode",
        "batch",
        "-source",
        str(tcl_path),
        "-notrace",
        "-journal",
        str(vivado_dir / "vivado.jou"),
        "-log",
        str(vivado_dir / "vivado.log"),
    ]
    completed = subprocess.run(
        cmd,
        cwd=str(vivado_dir),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout_seconds,
    )
    (vivado_dir / "vivado_console.log").write_text(completed.stdout or "", encoding="utf-8", errors="replace")

    _collect_stage_status(report, reports_dir)
    report["process"] = {"returncode": completed.returncode, "command": cmd}
    report["logs"] = _collect_logs(vivado_dir, project_dir)
    report["reports"] = _collect_reports(reports_dir)
    report["errors"] = _extract_errors(report["logs"])
    _finalize_status(report)
    return _write_report(vivado_dir, report)


def generate_tcl(
    target: VivadoTarget,
    logic_dir: Path,
    hdl_bundle: Path,
    tb_top_file: Path,
    project_dir: Path,
    reports_dir: Path,
) -> str:
    xdc_list = " ".join(_tcl_brace(p) for p in target.xdc_files)
    run_synth = _should_run_synth(target)
    run_impl = _should_run_impl(target)
    run_bitstream = _should_run_bitstream(target)
    sim_run = _sanitize_sim_time(target.simulation_run_time)
    probes = " ".join(_tcl_brace_text(p) for p in target.probe_signals)

    return f"""# Auto-generated by vivado_backend. Conservative Vivado 2017.4 project flow.
set project_name {_tcl_brace_text(target.project_name)}
set project_dir {_tcl_brace(project_dir)}
set report_dir {_tcl_brace(reports_dir)}
set logic_dir {_tcl_brace(logic_dir)}
file mkdir $project_dir
file mkdir $report_dir

proc write_text_file {{path text}} {{
    set fp [open $path "w"]
    puts $fp $text
    close $fp
}}

proc write_status {{stage status message}} {{
    global report_dir
    set fp [open "$report_dir/${{stage}}.status" "w"]
    puts $fp "status=$status"
    puts $fp "message=$message"
    close $fp
}}

proc run_stage {{stage body}} {{
    puts "RTL_AGENT_STAGE_BEGIN:$stage"
    set rc [catch {{uplevel 1 $body}} msg]
    if {{$rc != 0}} {{
        write_status $stage failed $msg
        puts "RTL_AGENT_STAGE_FAILED:$stage:$msg"
        error $msg
    }} else {{
        write_status $stage passed ok
        puts "RTL_AGENT_STAGE_PASSED:$stage"
    }}
}}

proc check_run_complete {{run_name}} {{
    set status [get_property STATUS [get_runs $run_name]]
    if {{![string match -nocase "*complete*" $status]}} {{
        error "$run_name did not complete. STATUS=$status"
    }}
}}

create_project $project_name $project_dir -part {_tcl_brace_text(target.part or "")} -force
add_files -fileset sources_1 -norecurse {_tcl_brace(hdl_bundle)}
add_files -fileset sim_1 -norecurse {_tcl_brace(tb_top_file)}
set_property file_type Verilog [get_files {_tcl_brace(hdl_bundle)}]
set_property file_type Verilog [get_files {_tcl_brace(tb_top_file)}]
set_property library xil_defaultlib [get_files {_tcl_brace(hdl_bundle)}]
set_property library xil_defaultlib [get_files {_tcl_brace(tb_top_file)}]
set_property used_in_simulation true [get_files {_tcl_brace(hdl_bundle)}]
set_property used_in_simulation true [get_files {_tcl_brace(tb_top_file)}]
catch {{set_property is_enabled true [get_files {_tcl_brace(hdl_bundle)}]}}
catch {{set_property is_enabled true [get_files {_tcl_brace(tb_top_file)}]}}
set xdc_files [list {xdc_list}]
foreach xdc $xdc_files {{
    if {{$xdc ne ""}} {{
        add_files -fileset constrs_1 -norecurse $xdc
    }}
}}

update_compile_order -fileset sources_1
set_property SOURCE_SET sources_1 [get_filesets sim_1]
update_compile_order -fileset sim_1
set_property source_mgmt_mode None [current_project]
if {{{_tcl_brace_text(target.rtl_top or "")} ne ""}} {{
    catch {{set_property top_file [lindex [get_files -quiet *hdl_bundle.v] 0] [get_filesets sources_1]}}
    set_property top {_tcl_brace_text(target.rtl_top or "")} [get_filesets sources_1]
    catch {{set_property top_auto_set false [get_filesets sources_1]}}
}}
if {{{_tcl_brace_text(target.tb_top or "")} ne ""}} {{
    catch {{set_property top_file [lindex [get_files -quiet *tb_top.v] 0] [get_filesets sim_1]}}
    set_property top {_tcl_brace_text(target.tb_top or "")} [get_filesets sim_1]
    catch {{set_property top_auto_set false [get_filesets sim_1]}}
}}
puts "RTL_AGENT_TOP_SOURCES=[get_property top [get_filesets sources_1]]"
puts "RTL_AGENT_TOP_SIM=[get_property top [get_filesets sim_1]]"

if {{{_tcl_bool(target.run_behavioral_sim)}}} {{
    run_stage sim {{
        launch_simulation -simset sim_1 -mode behavioral
        run {sim_run}
        close_sim
    }}
}} else {{
    write_status sim skipped "disabled by target"
}}

if {{{_tcl_bool(run_synth)}}} {{
    run_stage synth {{
        launch_runs synth_1 -jobs {max(1, target.jobs)}
        wait_on_run synth_1
        check_run_complete synth_1
        open_run synth_1
        catch {{report_utilization -file "$report_dir/synth_utilization.rpt"}}
        catch {{report_timing_summary -file "$report_dir/synth_timing_summary.rpt"}}
    }}
}} else {{
    write_status synth skipped "disabled or RTL top missing"
}}

if {{{_tcl_bool(target.check_ila or target.insert_ila)}}} {{
    run_stage ila {{
        set ila_report "$report_dir/ila_check.rpt"
        set fp [open $ila_report "w"]
        puts $fp "ILA/debug check report"
        puts $fp "Requested insert: {_tcl_text(target.insert_ila)}"
        set dbg_cores ""
        catch {{set dbg_cores [get_debug_cores -quiet *]}}
        puts $fp "Debug cores: $dbg_cores"
        set mark_debug_nets ""
        catch {{set mark_debug_nets [get_nets -hier -filter {{MARK_DEBUG == true}} -quiet]}}
        puts $fp "MARK_DEBUG nets: $mark_debug_nets"
        close $fp

        if {{{_tcl_bool(target.insert_ila)}}} {{
            set requested_probes [list {probes}]
            set missing [list]
            foreach probe $requested_probes {{
                set nets [get_nets -hier -quiet $probe]
                if {{[llength $nets] == 0}} {{
                    lappend missing $probe
                }} else {{
                    set_property MARK_DEBUG true $nets
                }}
            }}
            set clk_nets [get_nets -hier -quiet {_tcl_brace_text(target.ila_clock or "")}]
            if {{[llength $clk_nets] == 0}} {{
                lappend missing "ILA clock:{_tcl_text(target.ila_clock or "")}"
            }}
            if {{[llength $missing] > 0}} {{
                error "ILA probe/clock signal(s) not found: $missing"
            }}
            set fp [open $ila_report "a"]
            puts $fp "Applied MARK_DEBUG to requested probes. Full debug-core insertion is intentionally deferred to a later backend pass."
            close $fp
        }}
    }}
}} else {{
    write_status ila skipped "disabled by target"
}}

if {{{_tcl_bool(run_impl)}}} {{
    run_stage impl {{
        launch_runs impl_1 -jobs {max(1, target.jobs)}
        wait_on_run impl_1
        check_run_complete impl_1
        open_run impl_1
        catch {{report_timing_summary -file "$report_dir/impl_timing_summary.rpt"}}
        catch {{report_utilization -file "$report_dir/impl_utilization.rpt"}}
        catch {{report_drc -file "$report_dir/impl_drc.rpt"}}
    }}
}} else {{
    write_status impl skipped "missing XDC or disabled by target"
}}

if {{{_tcl_bool(run_bitstream)}}} {{
    run_stage bitstream {{
        launch_runs impl_1 -to_step write_bitstream -jobs {max(1, target.jobs)}
        wait_on_run impl_1
        check_run_complete impl_1
    }}
}} else {{
    write_status bitstream skipped "disabled or implementation skipped"
}}

puts "RTL_AGENT_VIVADO_DONE"
"""


def detect_tb_top(path: Path) -> str | None:
    modules = _verilog_modules(path)
    for preferred in ("tb_top", "tb"):
        if preferred in modules:
            return preferred
    for name in modules:
        if name.lower().startswith("tb") or "testbench" in name.lower():
            return name
    return modules[0] if modules else None


def detect_rtl_top(path: Path) -> str | None:
    modules = _verilog_modules(path)
    non_tb = [m for m in modules if not m.lower().startswith("tb") and "testbench" not in m.lower()]
    return non_tb[0] if non_tb else (modules[0] if modules else None)


def resolve_vivado_bin(vivado_bin: str | os.PathLike[str] | None) -> Path | None:
    if vivado_bin:
        p = Path(vivado_bin)
        return p.resolve() if p.exists() else None
    found = shutil.which("vivado.bat") or shutil.which("vivado")
    if found:
        return Path(found).resolve()
    if DEFAULT_VIVADO_BAT.exists():
        return DEFAULT_VIVADO_BAT
    return None


def get_vivado_version(vivado_exe: Path) -> str:
    try:
        result = subprocess.run(
            [str(vivado_exe), "-version"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=60,
        )
        for line in (result.stdout or "").splitlines():
            if "Vivado" in line:
                return line.strip()
        return (result.stdout or "").strip().splitlines()[0]
    except Exception as exc:  # pragma: no cover - diagnostic fallback
        return f"unknown ({exc})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Vivado 2017.4 backend on a logic_sim output directory.")
    parser.add_argument("--logic-sim-run-dir", required=True, help="Path to runs/<timestamp>/logic_sim/")
    parser.add_argument("--vivado-target-file", required=True, help="Path to vivado_target.md")
    parser.add_argument("--vivado-bin", default=None, help=r"Path to Vivado executable, e.g. C:\Xilinx\Vivado\2017.4\bin\vivado.bat")
    parser.add_argument("--output-dir", default=None, help="Optional output directory. Defaults to sibling runs/<timestamp>/vivado/")
    parser.add_argument("--flow", choices=("auto", "sim", "synth", "impl", "bitstream"), default="auto")
    parser.add_argument("--timeout-seconds", type=int, default=None)
    args = parser.parse_args(argv)

    try:
        report = run_vivado_backend(
            args.logic_sim_run_dir,
            args.vivado_target_file,
            vivado_bin=args.vivado_bin,
            output_dir=args.output_dir,
            flow=args.flow,
            timeout_seconds=args.timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        print(f"Vivado backend timed out after {exc.timeout} seconds.", file=sys.stderr)
        return 124
    except Exception as exc:
        print(f"Vivado backend failed before launch: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({"status": report["status"], "report": report["backend_report_path"]}, indent=2))
    return 0 if report["status"] == "passed" else 1


def _normalize_key(key: str) -> str:
    key = key.strip().lower()
    key = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    aliases = {
        "fpga_part": "part",
        "device_part": "part",
        "vivado_part": "part",
        "rtl_top_module": "rtl_top",
        "rtl_top": "rtl_top",
        "top": "rtl_top",
        "top_module": "rtl_top",
        "testbench_top": "tb_top",
        "tb_top": "tb_top",
        "simulation_top": "tb_top",
        "xdc": "xdc_files",
        "xdc_file": "xdc_files",
        "xdc_files": "xdc_files",
        "constraint": "xdc_files",
        "constraint_file": "xdc_files",
        "constraint_files": "xdc_files",
        "run_simulation": "run_behavioral_sim",
        "run_behavioral_simulation": "run_behavioral_sim",
        "behavioral_simulation": "run_behavioral_sim",
        "run_synthesis": "run_synthesis",
        "synthesis": "run_synthesis",
        "run_implementation": "run_implementation",
        "implementation": "run_implementation",
        "generate_bitstream": "generate_bitstream",
        "bitstream": "generate_bitstream",
        "check_ila": "check_ila",
        "insert_ila": "insert_ila",
        "ila_clock": "ila_clock",
        "debug_clock": "ila_clock",
        "probe": "probe_signals",
        "probes": "probe_signals",
        "probe_signals": "probe_signals",
        "simulation_run_time": "simulation_run_time",
        "sim_run_time": "simulation_run_time",
        "jobs": "jobs",
        "project": "project_name",
        "project_name": "project_name",
    }
    return aliases.get(key, key)


def _section_to_list_key(section: str) -> str | None:
    normalized = _normalize_key(section)
    if normalized in {"xdc_files", "probe_signals"}:
        return normalized
    return None


def _append_list_item(target: VivadoTarget, list_key: str, value: str, base_dir: Path) -> None:
    if list_key == "xdc_files":
        target.xdc_files.append(_resolve_data_path(value, base_dir))
    elif list_key == "probe_signals":
        target.probe_signals.append(value.strip())


def _set_target_value(target: VivadoTarget, key: str, value: str, base_dir: Path) -> None:
    if key == "part":
        target.part = _none_if_placeholder(value)
    elif key == "project_name":
        if value:
            target.project_name = value
    elif key == "rtl_top":
        target.rtl_top = _none_if_placeholder(value)
    elif key == "tb_top":
        target.tb_top = _none_if_placeholder(value)
    elif key == "xdc_files":
        for piece in _split_values(value):
            if piece and piece.lower() not in {"none", "no", "n/a"}:
                target.xdc_files.append(_resolve_data_path(piece, base_dir))
    elif key == "run_behavioral_sim":
        target.run_behavioral_sim = _parse_bool(value, default=True)
    elif key == "run_synthesis":
        target.run_synthesis = _parse_optional_bool(value)
    elif key == "run_implementation":
        target.run_implementation = _parse_optional_bool(value)
    elif key == "generate_bitstream":
        target.generate_bitstream = _parse_bool(value, default=False)
    elif key == "check_ila":
        target.check_ila = _parse_bool(value, default=True)
    elif key == "insert_ila":
        target.insert_ila = _parse_bool(value, default=False)
    elif key == "ila_clock":
        target.ila_clock = _none_if_placeholder(value)
    elif key == "probe_signals":
        target.probe_signals.extend([p for p in _split_values(value) if p])
    elif key == "simulation_run_time":
        if value:
            target.simulation_run_time = value
    elif key == "jobs":
        try:
            target.jobs = max(1, int(value))
        except ValueError:
            target.jobs = 1


def _parse_bool(value: str, *, default: bool) -> bool:
    parsed = _parse_optional_bool(value)
    return default if parsed is None else parsed


def _parse_optional_bool(value: str) -> bool | None:
    cleaned = value.strip().lower()
    if cleaned in {"auto", "default", ""}:
        return None
    if cleaned in {"yes", "y", "true", "1", "on", "enable", "enabled"}:
        return True
    if cleaned in {"no", "n", "false", "0", "off", "disable", "disabled", "skip", "skipped"}:
        return False
    return None


def _split_values(value: str) -> list[str]:
    return [p.strip().strip("`") for p in re.split(r"[,;]", value) if p.strip()]


def _none_if_placeholder(value: str) -> str | None:
    cleaned = value.strip().strip("`")
    if not cleaned or cleaned.lower() in {"none", "n/a", "na", "todo", "<part>", "<rtl_top>", "<tb_top>"}:
        return None
    return cleaned


def _resolve_data_path(value: str, base_dir: Path) -> Path:
    cleaned = value.strip().strip("`").strip('"')
    p = Path(cleaned)
    return p if p.is_absolute() else (base_dir / p).resolve()


def _verilog_modules(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return re.findall(r"(?m)^\s*module\s+([A-Za-z_][A-Za-z0-9_$]*)\s*(?:#\s*\(|\(|;)", text)


def _apply_flow_override(target: VivadoTarget, flow: str) -> None:
    if flow == "auto":
        return
    target.run_behavioral_sim = True
    target.run_synthesis = flow in {"synth", "impl", "bitstream"}
    target.run_implementation = flow in {"impl", "bitstream"}
    target.generate_bitstream = flow == "bitstream"


def _should_run_synth(target: VivadoTarget) -> bool:
    if target.run_synthesis is not None:
        return target.run_synthesis
    return bool(target.rtl_top)


def _should_run_impl(target: VivadoTarget) -> bool:
    if not target.xdc_files:
        return False
    if target.run_implementation is not None:
        return target.run_implementation
    return _should_run_synth(target)


def _should_run_bitstream(target: VivadoTarget) -> bool:
    return bool(target.generate_bitstream and _should_run_impl(target))


def _resolve_output_dir(logic_dir: Path, output_dir: str | os.PathLike[str] | None) -> Path:
    if output_dir:
        return Path(output_dir).resolve()
    if logic_dir.name == "logic_sim":
        return logic_dir.parent / "vivado"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    return logic_dir.parent / "runs" / stamp / "vivado"


def _base_report(logic_dir: Path, vivado_dir: Path, project_dir: Path, vivado_exe: Path | None, target: VivadoTarget) -> dict:
    stages = {name: {"status": "skipped", "message": "not run"} for name in STAGE_NAMES}
    return {
        "status": "failed",
        "vivado_version": None,
        "vivado_executable": str(vivado_exe) if vivado_exe else None,
        "logic_sim_run_dir": str(logic_dir),
        "project_dir": str(project_dir),
        "vivado_output_dir": str(vivado_dir),
        "target": {
            "part": target.part,
            "project_name": target.project_name,
            "rtl_top": target.rtl_top,
            "tb_top": target.tb_top,
            "xdc_files": [str(p) for p in target.xdc_files],
            "generate_bitstream": target.generate_bitstream,
            "check_ila": target.check_ila,
            "insert_ila": target.insert_ila,
            "probe_signals": target.probe_signals,
        },
        "stages": stages,
        "logs": {},
        "reports": {},
        "errors": [],
        "recommended_agent_action": "Inspect Vivado logs and update RTL, testbench, constraints, or vivado_target.md.",
    }


def _fail_without_running(report: dict, reports_dir: Path, message: str) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    report["status"] = "failed"
    report["errors"] = [message]
    report["recommended_agent_action"] = message
    report["stages"]["sim"] = {"status": "failed", "message": message}


def _write_report(vivado_dir: Path, report: dict) -> dict:
    report_path = vivado_dir / "backend_report.json"
    report["backend_report_path"] = str(report_path)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _collect_stage_status(report: dict, reports_dir: Path) -> None:
    for stage in STAGE_NAMES:
        status_path = reports_dir / f"{stage}.status"
        if not status_path.exists():
            continue
        parsed = {}
        for line in status_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                parsed[key.strip()] = value.strip()
        report["stages"][stage] = {
            "status": parsed.get("status", "failed"),
            "message": parsed.get("message", ""),
        }


def _collect_logs(vivado_dir: Path, project_dir: Path) -> dict:
    logs: dict[str, str] = {}
    candidates = [
        vivado_dir / "vivado.log",
        vivado_dir / "vivado.jou",
        vivado_dir / "vivado_console.log",
    ]
    for pattern in ("xsim.log", "runme.log", "*.log", "*.jou", "*.txt", "*.rst"):
        candidates.extend(project_dir.rglob(pattern))
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if path.exists() and path.is_file():
            logs[str(path)] = path.read_text(encoding="utf-8", errors="replace")[-12000:]
    return logs


def _collect_reports(reports_dir: Path) -> dict:
    reports = {}
    for path in reports_dir.glob("*"):
        if path.is_file() and path.suffix.lower() in {".rpt", ".txt", ".status"}:
            reports[str(path)] = path.read_text(encoding="utf-8", errors="replace")[-12000:]
    return reports


def _extract_errors(logs: dict[str, str]) -> list[str]:
    findings: list[str] = []
    pattern = re.compile(r"(ERROR:|CRITICAL WARNING:|FATAL|failed|Failed|CScript|Access is denied|syntax error|Timing constraints are not met)")
    for path, text in logs.items():
        for line in text.splitlines():
            if pattern.search(line):
                findings.append(f"{path}: {line.strip()}")
                if len(findings) >= 40:
                    return findings
    return findings


def _finalize_status(report: dict) -> None:
    failed = [name for name, stage in report["stages"].items() if stage.get("status") == "failed"]
    if failed:
        report["status"] = "failed"
        first = failed[0]
        report["recommended_agent_action"] = _recommended_action(first, report)
        return
    ran_any = any(stage.get("status") == "passed" for stage in report["stages"].values())
    report["status"] = "passed" if ran_any else "failed"
    if report["status"] == "passed":
        if report["stages"]["impl"]["status"] == "skipped":
            report["recommended_agent_action"] = "Vivado completed requested stages. Add XDC constraints to enable implementation and bitstream flow."
        else:
            report["recommended_agent_action"] = "Vivado completed requested stages. Review timing/utilization reports before hardware handoff."


def _recommended_action(stage: str, report: dict) -> str:
    if stage == "sim":
        return "Fix RTL/testbench syntax, elaboration, or simulation finish behavior, then rerun logic_sim and Vivado sim."
    if stage == "synth":
        return "Fix synthesizability issues or set the correct RTL top in vivado_target.md."
    if stage == "impl":
        return "Fix XDC constraints, placement/routing errors, or resource issues. Do not rewrite RTL for timing closure automatically."
    if stage == "bitstream":
        return "Inspect implementation and write_bitstream logs; bitstream failed after implementation was requested."
    if stage == "ila":
        return "Check ILA probe names and ILA clock in vivado_target.md; only explicit existing signals are supported."
    return "Inspect Vivado logs and update RTL, testbench, constraints, or vivado_target.md."


def _sanitize_sim_time(value: str) -> str:
    cleaned = value.strip().lower()
    if cleaned == "all":
        return "all"
    match = re.match(r"^([0-9]+)\s*(ps|ns|us|ms)$", cleaned)
    if match:
        return f"{match.group(1)} {match.group(2)}"
    return "10 us"


def _tcl_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def _tcl_brace(path: Path) -> str:
    return "{" + _tcl_path(path) + "}"


def _tcl_text(value: str | bool) -> str:
    return str(value).replace("}", "\\}")


def _tcl_brace_text(value: str) -> str:
    return "{" + _tcl_text(value) + "}"


def _tcl_bool(value: bool) -> str:
    return "1" if value else "0"


if __name__ == "__main__":
    raise SystemExit(main())
