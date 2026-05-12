from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional


DEFAULT_DEVICE_KIND = "generic_rtl"
PRESET_DIR = os.path.join("prompts", "device_presets")


def preset_dir(repo_root: str) -> str:
    return os.path.join(repo_root, PRESET_DIR)


def normalize_device_kind(value: str) -> str:
    normalized = (value or DEFAULT_DEVICE_KIND).strip().lower().replace("-", "_")
    normalized = re.sub(r"[^a-z0-9_]+", "_", normalized)
    normalized = normalized.strip("_")
    return normalized or DEFAULT_DEVICE_KIND


def list_builtin_device_kinds(repo_root: str) -> List[str]:
    root = preset_dir(repo_root)
    if not os.path.isdir(root):
        return []
    names: List[str] = []
    for filename in os.listdir(root):
        if filename.endswith(".md"):
            names.append(os.path.splitext(filename)[0])
    return sorted(names)


def load_builtin_device_preset(repo_root: str, device_kind: str) -> str:
    normalized = normalize_device_kind(device_kind)
    path = os.path.join(preset_dir(repo_root), f"{normalized}.md")
    if not os.path.exists(path):
        available = ", ".join(list_builtin_device_kinds(repo_root))
        raise ValueError(f"unknown device_kind={normalized!r}. Available built-ins: {available}")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def load_custom_device_preset(path: str) -> str:
    if not path:
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


NON_RTL_PATTERNS = [
    (r"\bpcb\b", "PCB"),
    (r"\bprinted\s+circuit\s+board\b", "printed circuit board"),
    (r"\bboard\s+layout\b", "board layout"),
    (r"\bschematic\s+capture\b", "schematic capture"),
    (r"\bspice\b", "SPICE"),
    (r"\banalog\b", "analog"),
    (r"\bop[- ]?amp\b", "op-amp"),
    (r"\boperational\s+amplifier\b", "operational amplifier"),
    (r"\btransistor[- ]?level\b", "transistor-level"),
    (r"\bmosfet\b", "MOSFET"),
    (r"\bbjt\b", "BJT"),
    (r"\bresistor\b", "resistor"),
    (r"\bcapacitor\b", "capacitor"),
    (r"\binductor\b", "inductor"),
    (r"\bmechanical\b", "mechanical"),
    (r"\benclosure\b", "enclosure"),
    (r"\bpower\s+supply\b", "power supply"),
    (r"\bbuck\s+converter\b", "buck converter"),
    (r"\bboost\s+converter\b", "boost converter"),
    (r"\bdc[- ]?dc\b", "DC-DC"),
    (r"\bldo\b", "LDO"),
    (r"\bradio\s+frequency\b", "radio frequency"),
    (r"\bantenna\b", "antenna"),
]


def find_non_rtl_reasons(*texts: str) -> List[str]:
    joined = "\n".join(t for t in texts if t).lower()
    reasons: List[str] = []
    for pattern, label in NON_RTL_PATTERNS:
        if re.search(pattern, joined):
            reasons.append(label)
    return sorted(set(reasons))


def make_device_preset_context(
    *,
    device_kind: str,
    builtin_preset: str,
    custom_preset: str,
) -> Dict[str, Any]:
    return {
        "device_kind": normalize_device_kind(device_kind),
        "builtin_preset": builtin_preset.strip(),
        "custom_preset": custom_preset.strip(),
        "precedence": [
            "explicit user_goal requirements",
            "custom device preset",
            "built-in device preset",
            "design_profile defaults",
            "generic global defaults",
        ],
    }
