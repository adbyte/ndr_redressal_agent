"""Local release gate. Never invokes a live smoke test."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[4]
env = dict(os.environ, DATABASE_URL="sqlite://", TMS_API_KEY="",
           INPROCESS_WORKERS="false", LLM_PROVIDER="deterministic",
           GEMINI_API_KEY="", NEXT_TELEMETRY_DISABLED="1")
for name in ("README.md", "ARCHITECTURE.md", "docs/discovery.md", "docs/API_REFERENCE.md",
             "docs/AI_USAGE.md", "docs/DEPLOYMENT.md", "docs/TEST_REPORT.md", "docs/WALKTHROUGH.md"):
    if not (root / name).is_file():
        raise SystemExit(f"Missing {name}")
checks = ["scripts.api_reference --check", "ruff check .", "ruff format --check .",
          "mypy app scripts", "pytest -q", "scripts.dialogue_eval --mode offline"]
if (root / "data/raw/challenge-pack/sample_conversations.jsonl").is_file():
    checks.append("scripts.evaluate_samples")
for command in checks:
    subprocess.run([sys.executable, "-m", *command.split()], cwd=root / "backend",
                   env=env, check=True, stdout=subprocess.DEVNULL if command == "scripts.evaluate_samples" else None)
for script in ("lint", "typecheck", "test", "build"):
    subprocess.run(["npm.cmd" if os.name == "nt" else "npm", "run", script],
                   cwd=root / "frontend", env=env, check=True)
