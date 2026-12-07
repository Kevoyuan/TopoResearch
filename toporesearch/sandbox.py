"""Isolated container sandbox policy and fail-closed worker execution."""

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import sys

from .engine import PACKAGE, invoke


@dataclass(frozen=True)
class SandboxPolicy:
    """Execution isolation policy for untrusted propose_design workers."""

    mode: str = "process"
    image: str = "toporesearch-sandbox:latest"
    memory_limit: str = "512m"
    cpus: str = "1.0"
    pids_limit: int = 64
    tmpfs_size: str = "64m"
    allow_strategies_helper: bool = False

    def __post_init__(self):
        if self.mode not in ("process", "docker"):
            raise ValueError(f"unsupported sandbox mode: {self.mode!r}")
        if not self.image or not self.image.strip():
            raise ValueError("sandbox image must be non-empty")
        if int(self.pids_limit) < 1:
            raise ValueError("pids_limit must be positive")


def check_docker_available(timeout: float = 5.0) -> tuple:
    """Verify Docker CLI and daemon availability without modifying host state."""
    docker_bin = shutil.which("docker")
    if docker_bin is None:
        return False, "docker CLI not found on PATH"
    try:
        proc = subprocess.run(
            [docker_bin, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"docker daemon probe failed: {exc}"
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = msg[-1] if msg else f"exit code {proc.returncode}"
        return False, f"docker daemon unavailable: {detail}"
    return True, proc.stdout.strip() or "ok"


def build_docker_command(work: Path, worker_path: Path, policy: SandboxPolicy, *,
                         set_env=None) -> list:
    """Construct a locked-down read-only/network-disabled docker run command."""
    work = Path(work).resolve()
    design_file = work / "design.py"
    if not design_file.is_file():
        raise ValueError("sandbox workspace must contain design.py")
    worker_file = Path(worker_path).resolve()
    if not worker_file.is_file():
        raise ValueError("worker entrypoint not found")

    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network=none",
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,noexec,nosuid,size={policy.tmpfs_size}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--user",
        "65534:65534",
        "--memory",
        policy.memory_limit,
        "--cpus",
        policy.cpus,
        "--pids-limit",
        str(policy.pids_limit),
        "-v",
        f"{design_file}:/workspace/design.py:ro",
        "-v",
        f"{worker_file}:/opt/runner/worker.py:ro",
    ]
    if policy.allow_strategies_helper:
        strategies_file = (PACKAGE / "strategies.py").resolve()
        cmd.extend([
            "-v",
            f"{strategies_file}:/opt/toporesearch/strategies.py:ro",
        ])
    for name, value in (set_env or {}).items():
        cmd.extend(["-e", f"{name}={value}"])
    cmd.extend([
        "-w",
        "/workspace",
        policy.image,
        "python3",
        "-I",
        "/opt/runner/worker.py",
    ])
    return cmd


def invoke_sandboxed(
    work: Path,
    worker_path: Path,
    deadline: float,
    data: bytes,
    policy: SandboxPolicy,
    *,
    set_env=None,
) -> bytes:
    """Run worker.py under the requested SandboxPolicy, failing closed if unavailable."""
    if policy.mode == "process":
        return invoke(
            [sys.executable, "-I", str(worker_path)], work, deadline, data,
            set_env=set_env,
        )
    if policy.mode == "docker":
        ok, reason = check_docker_available()
        if not ok:
            raise RuntimeError(
                f"Docker sandbox unavailable (fail-closed; no host fallback): {reason}"
            )
        cmd = build_docker_command(work, worker_path, policy, set_env=set_env)
        return invoke(cmd, work, deadline, data, extra_env=())
    raise ValueError(f"unsupported sandbox mode: {policy.mode!r}")
