"""The container in which the model's commands and HyperFrames run.

No network, no secret, no capability, bounded resources. The only host files it sees
are the base video and, if asked, the mascot and the skills, read-only:
everything else is copied in or out through `docker exec`.
"""

import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path

IMAGE = "tutogen-editing-trial"
OUTPUT_LIMIT = 8_000  # characters returned to the model per command
FILE_LIMIT = 500_000_000


def daemon_path(path: Path) -> Path:
    """Translate a worker bind mount into the path visible to its Docker daemon."""
    path = path.resolve()
    if root := os.environ.get("TUTOGEN_DOCKER_DATA_ROOT"):
        return Path(root) / path.relative_to(Path("/app/data"))
    return path


class Sandbox:
    def __init__(
        self,
        base: Path,
        skills: Path | None = None,
        output_limit: int = OUTPUT_LIMIT,
        image: str = IMAGE,
        mascot: Path | None = None,
    ) -> None:
        self.image = image
        self.name = f"tutogen-trial-{uuid.uuid4().hex[:8]}"
        self.output_limit = output_limit
        self.mounts = ["--volume", f"{daemon_path(base)}:/work/assets/base.mp4:ro"]
        if mascot:
            target = "/work/assets/mascot.png"
            self.mounts += ["--volume", f"{daemon_path(mascot)}:{target}:ro"]
        if skills:
            self.mounts += ["--volume", f"{daemon_path(skills)}:/work/skills:ro"]

    def __enter__(self) -> "Sandbox":
        subprocess.run(
            [
                *("docker", "run", "--detach", "--rm", "--init", "--name", self.name),
                *("--network", "none", "--cap-drop", "ALL"),
                *("--security-opt", "no-new-privileges"),
                *("--memory", "4g", "--cpus", "4", "--pids-limit", "1024"),
                *("--shm-size", "1g"),
                *(
                    ["--label", "tutogen.job=" + os.environ["TUTOGEN_SANDBOX_LABEL"]]
                    if os.environ.get("TUTOGEN_SANDBOX_LABEL")
                    else []
                ),
                *self.mounts,
                self.image,
            ],
            check=True,
            capture_output=True,
        )
        return self

    def __exit__(self, *_: object) -> None:
        subprocess.run(["docker", "rm", "--force", self.name], capture_output=True)

    def bash(self, command: str, timeout: int = 240) -> tuple[int, str]:
        """Run a command in /work. Return its exit code and its truncated output."""
        # The timeout and the truncation apply inside the container: `docker exec`
        # would leave the command running, and a huge output would fill our memory.
        wrapper = (
            'set -o pipefail; timeout -k 5 "$1" bash -c "$2" 2>&1 </dev/null'
            ' | head -c 200000; exit "${PIPESTATUS[0]}"'
        )
        result = subprocess.run(
            [
                *("docker", "exec", self.name, "bash", "-c", wrapper, "bash"),
                *(str(timeout), command),
            ],
            capture_output=True,
            timeout=timeout + 30,
        )
        output = (result.stdout + result.stderr).decode(errors="replace")
        if len(output) > self.output_limit:
            half = self.output_limit // 2
            output = f"{output[:half]}\n[… truncated …]\n{output[-half:]}"
        if result.returncode == 124:
            output += f"\n[stopped after {timeout} s]"
        return result.returncode, output

    def write(self, path: str, content: str) -> None:
        subprocess.run(
            ["docker", "exec", "-i", self.name, "tee", path],
            input=content.encode(),
            stdout=subprocess.DEVNULL,
            check=True,
        )

    def read(self, path: str, limit: int = FILE_LIMIT) -> bytes:
        result = subprocess.run(
            ["docker", "exec", self.name, "head", "-c", str(limit + 1), "--", path],
            capture_output=True,
        )
        if result.returncode:
            raise FileNotFoundError(path)
        if len(result.stdout) > limit:
            raise ValueError(f"{path} exceeds read limit")
        return result.stdout

    def save_project(self, destination: Path) -> None:
        """Copy the complete project, excluding installed tools and skill references."""
        if destination.exists():
            shutil.rmtree(destination)
        destination.mkdir(parents=True)
        code, text = self.bash(
            "tar --exclude='./node_modules' --exclude='./skills' "
            "--exclude='./.git' --exclude='./.hyperframes' -cf /tmp/project.tar ."
        )
        if code:
            raise RuntimeError(text)
        subprocess.run(
            [
                "docker",
                "cp",
                self.name + ":/tmp/project.tar",
                str(destination / "project.tar"),
            ],
            check=True,
        )
        # Extraction stays local and rejects links and path traversal.
        archive = destination / "project.tar"
        with tarfile.open(archive) as source:
            for member in source.getmembers():
                target = (destination / member.name).resolve()
                if not target.is_relative_to(destination.resolve()) or not (
                    member.isfile() or member.isdir()
                ):
                    raise ValueError("unsafe project archive entry")
            source.extractall(destination, filter="data")
        archive.unlink()

    def restore_project(self, source: Path) -> None:
        """Restore copied files without ever replacing the read-only verified base."""
        with tempfile.TemporaryFile() as payload:
            with tarfile.open(fileobj=payload, mode="w") as archive:
                for path in source.rglob("*"):
                    if path.is_symlink():
                        raise ValueError("saved project may not contain symbolic links")
                    relative = path.relative_to(source).as_posix()
                    if path.is_file() and relative != "assets/base.mp4":
                        archive.add(path, arcname=relative, recursive=False)
            payload.seek(0)
            # Extract as the container user so subsequent model edits can write files.
            subprocess.run(
                ["docker", "exec", "-i", self.name, "tar", "-xf", "-", "-C", "/work"],
                stdin=payload,
                check=True,
            )

    def image_id(self) -> str:
        """Identify the actual image used by this container, independent of its tag."""
        return subprocess.run(
            ["docker", "inspect", "--format", "{{.Image}}", self.name],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
