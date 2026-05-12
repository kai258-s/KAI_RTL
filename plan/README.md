# Plan Module

`plan/` turns a rough RTL hardware idea into a `logic_sim`-ready goal prompt.
It reuses the existing LLM configuration from `logic_sim`, including DeepSeek
V4-Pro thinking mode when DeepSeek is selected.

Run a local smoke plan:

```bash
python -m plan --mock --input "4-bit counter"
```

For real LLM planning, configure the API key from KAI RTL first:

```text
/api set deepseek your-api-key
```

Or create global `~/.kai_rtl/.env` manually:

```text
LLM_PROVIDER=deepseek
LLM_API_URL=https://api.deepseek.com
LLM_MODEL=deepseek-v4-pro
LLM_API_KEY=your-api-key
```

Outputs:

```text
runs/<timestamp>/plan/
  user_goal.generated.txt
  plan_report.json
```

The generated goal is RTL-only. PCB, analog, transistor-level, mechanical, and
power-supply requests are rejected before they reach `logic_sim`.
