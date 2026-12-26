"""Cross-process Python bridge for JLCEDA Pro (嘉立创EDA专业版 v4.1+) CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

DEFAULT_CANDIDATES = [
    r"D:\lceda\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\LCEDA-Pro\lceda-pro.exe",
    r"C:\Program Files (x86)\LCEDA-Pro\lceda-pro.exe",
    r"D:\Program Files\LCEDA-Pro\lceda-pro.exe",
]


class LCEDACLIError(RuntimeError):
    """Raised when a JLCEDA Pro CLI invocation fails."""


def find_lceda_executable(explicit_path: Optional[str] = None) -> str:
    """Locate the lceda-pro executable via explicit path, env var, PATH, or common install folders."""
    if explicit_path:
        if Path(explicit_path).is_file():
            return explicit_path
        raise LCEDACLIError(f"指定的嘉立创EDA可执行文件不存在: {explicit_path}")

    env_path = os.environ.get("LCEDA_PRO_PATH")
    if env_path and Path(env_path).is_file():
        return env_path

    on_path = shutil.which("lceda-pro") or shutil.which("lceda-pro.exe")
    if on_path:
        return on_path

    for cand in DEFAULT_CANDIDATES:
        if Path(cand).is_file():
            return cand

    raise LCEDACLIError(
        "未找到 lceda-pro.exe。请通过 --exe 参数或环境变量 LCEDA_PRO_PATH 指定嘉立创EDA专业版路径。"
    )


class LCEDABridge:
    """Reliable wrapper over JLCEDA Pro CLI (`session list`, `invoke`, `doc api`)."""

    def __init__(self, exe_path: Optional[str] = None, session_id: Optional[str] = None):
        self.exe = find_lceda_executable(exe_path)
        self._session_id = session_id

    def run_cli(self, *args: str, timeout: int = 60) -> dict[str, Any]:
        proc = subprocess.run(
            [self.exe, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = proc.stdout.strip()
        try:
            return json.loads(out)
        except Exception:
            return {
                "ok": False,
                "raw_stdout": out,
                "raw_stderr": proc.stderr.strip(),
                "returncode": proc.returncode,
            }

    def list_sessions(self) -> list[dict[str, Any]]:
        res = self.run_cli("session", "list", timeout=20)
        if not res.get("ok"):
            raise LCEDACLIError(f"获取嘉立创EDA会话列表失败: {res}")
        return list(res.get("value") or [])

    def get_active_session(self) -> str:
        if self._session_id:
            return self._session_id
        sessions = self.list_sessions()
        alive = [s for s in sessions if s.get("status") == "alive"]
        if not alive:
            raise LCEDACLIError("未检测到正在运行的嘉立创EDA专业版会话，请先启动客户端并打开工程。")
        self._session_id = str(alive[0]["sessionId"])
        return self._session_id

    def invoke(
        self,
        js_code: str,
        args: Optional[dict[str, Any]] = None,
        timeout: int = 60,
    ) -> Any:
        session_id = self.get_active_session()
        fd, temp_path = tempfile.mkstemp(suffix=".js", prefix="lceda_guard_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(js_code)
            cmd = [
                "invoke",
                "--session",
                session_id,
                "--code-file",
                temp_path.replace("\\", "/"),
                "--timeout",
                str(timeout * 1000),
            ]
            if args is not None:
                cmd += ["--args", json.dumps(args, ensure_ascii=False)]
            res = self.run_cli(*cmd, timeout=timeout + 15)
        finally:
            try:
                os.remove(temp_path)
            except OSError:
                pass

        if not res.get("ok"):
            raise LCEDACLIError(f"CLI 执行失败: {json.dumps(res, ensure_ascii=False)}")
        return res.get("value")
