"""Turn off py-xiaozhi's local tools so the cloud cannot use the PC's camera, screen or apps.

Run once before the client's first start, with the client's Python, from its folder:
  cd ~/xiaozhi-test
  XIAOZHI_DATA_DIR=~/xiaozhi-test-data ~/xiaozhi-test-venv/Scripts/python.exe <path>/tools/xiaozhi_lockdown.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from src.mcp.mcp_server import McpServer
from src.mcp.tools.camera import register_camera_tools
from src.mcp.tools.screenshot import register_screenshot_tools
from src.utils.config_manager import ConfigManager

NAME = re.compile(r"""['"]((?:self|music_player)(?:\.[a-zA-Z0-9_]+)+)['"]""")


class FakeCamera:
    def __getattr__(self, _name):
        return None


def main():
    config = ConfigManager()
    for key in ["MCP_PLUGINS.ENABLED", "SHORTCUTS.ENABLED", "WAKE_WORD_OPTIONS.USE_WAKE_WORD"]:
        config.update_config(key, False)

    names = set()
    for path in Path("src/mcp/tools").rglob("register*.py"):
        names |= set(NAME.findall(path.read_text(encoding="utf-8")))
    register_camera_tools(lambda tool: names.add(tool.name), FakeCamera())
    register_screenshot_tools(lambda tool: names.add(tool.name), FakeCamera())
    server = McpServer(config=config)
    server.register_builtin_tools()
    names |= {tool.name for tool in server._iter_enabled_tools()}
    config.update_config("MCP_TOOLS.DISABLED", sorted(names))

    visible = [tool.name for tool in server._iter_enabled_tools()]
    print(f"Disabled {len(names)} tools. Still visible: {visible}")
    if visible:
        raise SystemExit("Some local tools are still enabled; do not start the client.")


if __name__ == "__main__":
    main()
