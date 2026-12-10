"""Per-workload Docker workspaces, tiered by data class.

Tier A (PUBLIC, FCI): a hardened standard container (read-only root, no
privileges, all capabilities dropped, no-new-privileges, memory/CPU/PID limits,
non-root user) with one bind-mounted directory under ``settings.workspace_root``
that belongs to that workload alone. Networking is off unless an egress network
is configured, and the allowlist is handed to an :class:`EgressHook`.

Tier B (CUI) runs only when ``CHIMERA_CUI_ENCLAVE_ENABLED`` says a FedRAMP
Moderate+ enclave host is in place; otherwise it is refused. Inside the enclave
the container never gets a network.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from chimera.core.enums import DataClass
from chimera.core.errors import DataPolicyError, ExternalToolError
from chimera.core.policy import EngagementPolicy
from chimera.execution_env.settings import ExecutionSettings

WORKLOAD_LABEL = "chimera.workload_id"
TIER_LABEL = "chimera.tier"
CONTAINER_DIR = "/workspace"
_NANO = 1_000_000_000


def workload_dir(root: Path, workload_id: uuid.UUID) -> Path:
    """The workload's own directory under ``root``; never shared with another workload."""
    base = root.resolve()
    path = (base / str(workload_id)).resolve()
    if path.parent != base:
        raise DataPolicyError(f"workspace path escapes the workspace root: {path}")
    return path


class EgressHook(Protocol):
    """Applies a workload's egress allowlist (e.g. configures an egress proxy)."""

    def apply(self, workload_id: uuid.UUID, container_id: str, allowlist: list[str]) -> None: ...


@dataclass(frozen=True)
class WorkspaceSpec:
    """Everything needed to create one workload's container."""

    workload_id: uuid.UUID
    tier: str
    name: str
    host_dir: Path
    run_kwargs: dict[str, Any] = field(default_factory=dict)


class WorkspaceManager:
    """Creates, finds and removes workload containers through an injected Docker client.

    Args:
        client: A ``docker.DockerClient`` (tests pass a fake with ``containers``).
        image: Image for every workspace.
        root: Directory holding one sub-directory per workload.
        settings: Module 4 settings.
        egress_hook: Called with the allowlist after a networked container starts.
    """

    def __init__(
        self,
        client: Any,
        *,
        image: str,
        root: Path,
        settings: ExecutionSettings,
        egress_hook: EgressHook | None = None,
    ) -> None:
        self._client = client
        self._image = image
        self._root = root.resolve()
        self._settings = settings
        self._egress = egress_hook

    def host_dir_for(self, workload_id: uuid.UUID) -> Path:
        """The workload's own directory; never shared with another workload."""
        return workload_dir(self._root, workload_id)

    def spec_for(self, policy: EngagementPolicy) -> WorkspaceSpec:
        """Build the container spec for this engagement's data class.

        Raises:
            DataPolicyError: CUI without a configured enclave.
        """
        s = self._settings
        tier = "A"
        if policy.data_class is DataClass.CUI:
            if not s.cui_enclave_enabled:
                raise DataPolicyError(
                    "CUI enclave not configured: CUI workloads need a FedRAMP Moderate+ "
                    "enclave host (set CHIMERA_CUI_ENCLAVE_ENABLED once it exists)"
                )
            tier = "B"
        wid = str(policy.workload_id)
        host_dir = self.host_dir_for(policy.workload_id)
        kwargs: dict[str, Any] = {
            "image": self._image,
            "command": ["sleep", "infinity"],
            "name": f"chimera-ws-{wid}",
            "detach": True,
            "labels": {
                WORKLOAD_LABEL: wid,
                TIER_LABEL: tier,
                "chimera.data_class": policy.data_class.value,
            },
            "read_only": True,
            "privileged": False,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "user": "1000:1000",
            "mem_limit": s.workspace_mem_limit,
            "memswap_limit": s.workspace_mem_limit,
            "nano_cpus": int(s.workspace_cpus * _NANO),
            "pids_limit": s.workspace_pids_limit,
            "tmpfs": {"/tmp": "rw,noexec,nosuid,size=64m"},  # noqa: S108 (container path)
            "volumes": {str(host_dir): {"bind": CONTAINER_DIR, "mode": "rw"}},
            "environment": {"CHIMERA_WORKLOAD_ID": wid},
        }
        if tier == "B" or s.workspace_network is None:
            kwargs["network_mode"] = "none"
        else:
            kwargs["network"] = s.workspace_network
        if tier == "B" and s.enclave_runtime:
            kwargs["runtime"] = s.enclave_runtime
        return WorkspaceSpec(
            workload_id=policy.workload_id,
            tier=tier,
            name=kwargs["name"],
            host_dir=host_dir,
            run_kwargs=kwargs,
        )

    def _find(self, workload_id: uuid.UUID) -> Any | None:
        found = self._client.containers.list(
            all=True, filters={"label": f"{WORKLOAD_LABEL}={workload_id}"}
        )
        for container in found:
            if container.labels.get(WORKLOAD_LABEL) == str(workload_id):
                return container
        return None

    def ensure(self, policy: EngagementPolicy) -> str:
        """Return the id of the workload's running container, creating it if needed."""
        spec = self.spec_for(policy)
        existing = self._find(policy.workload_id)
        if existing is not None:
            if getattr(existing, "status", "running") != "running":
                existing.start()
            return str(existing.id)
        spec.host_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            container = self._client.containers.run(**spec.run_kwargs)
        except Exception as exc:
            raise ExternalToolError(f"docker: could not start {spec.name}: {exc}") from exc
        if "network" in spec.run_kwargs and self._egress is not None:
            self._egress.apply(
                policy.workload_id,
                str(container.id),
                list(self._settings.workspace_egress_allowlist),
            )
        return str(container.id)

    def remove(self, workload_id: uuid.UUID) -> bool:
        """Stop and delete the workload's container (its directory is kept)."""
        container = self._find(workload_id)
        if container is None:
            return False
        container.remove(force=True)
        return True
