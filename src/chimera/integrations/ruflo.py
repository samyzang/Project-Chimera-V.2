"""Lifecycle management of the Meta-Agent through ruvnet/ruflo.

Ruflo is a Node.js orchestrator with no Python API, so this adapter drives its
CLI (``ruflo agent spawn|status|stop``) as a subprocess with JSON output. The
command used to launch it comes from ``CHIMERA_RUFLO_COMMAND``. Arguments are
passed as a list (no shell), so task text cannot inject commands.
"""

from __future__ import annotations

import asyncio
import json
import shlex
from typing import Any

from pydantic import BaseModel

from chimera.core.config import Settings
from chimera.core.errors import ExternalToolError


class RufloAgentHandle(BaseModel):
    """Identifies an agent ruflo is managing."""

    agent_id: str
    name: str
    raw: dict[str, Any] = {}


class RufloManager:
    """Spawn, inspect and stop ruflo-managed agents."""

    def __init__(self, settings: Settings, *, timeout_s: float = 120.0) -> None:
        self._base = shlex.split(settings.ruflo_command)
        self._timeout = timeout_s

    async def spawn_meta_agent(self, *, name: str, task: str, model: str) -> RufloAgentHandle:
        """Start the Meta-Agent that architects a workload's swarm."""
        data = await self._run(
            "agent",
            "spawn",
            "--type",
            "architect",
            "--name",
            name,
            "--provider",
            "anthropic",
            "--model",
            model,
            "--task",
            task,
        )
        agent_id = str(data.get("id") or data.get("agentId") or name)
        return RufloAgentHandle(agent_id=agent_id, name=name, raw=data)

    async def status(self, agent_id: str) -> dict[str, Any]:
        return await self._run("agent", "status", "--id", agent_id)

    async def stop(self, agent_id: str, *, force: bool = False) -> None:
        args = ["agent", "stop", agent_id]
        if force:
            args.append("--force")
        await self._run(*args)

    async def _run(self, *args: str) -> dict[str, Any]:
        cmd = [*self._base, *args, "--format", "json", "--no-color"]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise ExternalToolError(
                f"ruflo not runnable ({cmd[0]} missing); install Node.js"
            ) from exc
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), self._timeout)
        except TimeoutError as exc:
            proc.kill()
            raise ExternalToolError(f"ruflo {' '.join(args[:2])} timed out") from exc
        if proc.returncode != 0:
            raise ExternalToolError(
                f"ruflo {' '.join(args[:2])} exited {proc.returncode}: {stderr.decode()[-500:]}"
            )
        return _parse_json_tail(stdout.decode())


def _parse_json_tail(output: str) -> dict[str, Any]:
    """Parse the last JSON object in CLI output (ruflo may print banners before it)."""
    start = output.find("{")
    if start == -1:
        return {"output": output.strip()}
    try:
        parsed = json.loads(output[start:])
    except json.JSONDecodeError:
        return {"output": output.strip()}
    return parsed if isinstance(parsed, dict) else {"data": parsed}
