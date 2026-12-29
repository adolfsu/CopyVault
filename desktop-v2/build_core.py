"""构建 Tauri 使用的 Python 标准输入/输出 sidecar。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from PyInstaller.__main__ import run


ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
RESOURCES = ROOT / "src-tauri" / "resources"


def main():
    RESOURCES.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".core-build-", dir=ROOT) as temporary:
        staging = Path(temporary)
        run(
            [
                "--onefile",
                "--console",
                "--noupx",
                "--name",
                "market-library-core",
                "--paths",
                str(PROJECT),
                "--specpath",
                str(staging),
                "--workpath",
                str(staging / "work"),
                "--distpath",
                str(staging / "output"),
                str(ROOT / "core_stdio.py"),
            ]
        )
        source = staging / "output" / "market-library-core.exe"
        source.replace(RESOURCES / source.name)


if __name__ == "__main__":
    main()
