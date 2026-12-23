"""从当前检出生成今日 V2 录制所用的两份独立源码目录。"""

import argparse
import hashlib
from pathlib import Path
import subprocess


def write_copy(source, target):
    content = source.read_bytes().replace(b"\r\n", b"\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return f"{hashlib.sha256(content).hexdigest()}  "


def prepare(profile, output, files):
    output.mkdir()
    checksums = []
    for destination, source in sorted(files.items()):
        checksum = write_copy(source, output / destination)
        checksums.append(checksum + destination)
    (output / "SHA256SUMS").write_bytes(("\n".join(checksums) + "\n").encode())
    print(f"{profile} {len(checksums)} 个文件 → {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="待创建的输出目录")
    args = parser.parse_args()
    deployment = Path(__file__).resolve().parent
    repo = deployment.parents[1]
    tracked = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files", "-z", "--",
         "robot_referee/network_service", "robot_strategy"]
    ).decode().split("\0")
    strategy = {
        path: repo / path for path in tracked
        if path.startswith("robot_strategy/") and path != "robot_strategy/tools/V2-1217.md"
    }
    c_files = {path: repo / path for path in tracked if path.startswith("robot_referee/")}
    c_files.update(strategy)
    c_files.update({name: deployment / "C" / name for name in ("start_c.sh", "check.py", "VERSION.txt")})
    d_files = dict(strategy)
    overlay = deployment / "D"
    for source in overlay.rglob("*.py"):
        d_files[source.relative_to(overlay).as_posix()] = source
    d_files["start_d.sh"] = repo / "start_v2_d.sh"

    args.output.mkdir()
    prepare("C", args.output / "C", c_files)
    prepare("D", args.output / "D", d_files)


if __name__ == "__main__":
    main()
