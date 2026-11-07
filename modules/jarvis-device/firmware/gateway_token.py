"""Writes the gateway token from ~/.ai_api.env into a header in the build folder, so it stays out of the project."""
from pathlib import Path

Import("env")

env_file = Path.home() / ".ai_api.env"
values = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines()
              if "=" in line and not line.lstrip().startswith("#"))
token = values.get("GATEWAY_TOKEN", "").strip().strip('"\'')
if not token:
    print(f"GATEWAY_TOKEN is missing from {env_file}")
    env.Exit(1)

generated = Path(env.subst("$BUILD_DIR")) / "generated"
generated.mkdir(parents=True, exist_ok=True)
(generated / "gateway_token.h").write_text(f'#pragma once\n#define GATEWAY_TOKEN "{token}"\n', encoding="utf-8")
env.Append(CPPPATH=[str(generated)])
