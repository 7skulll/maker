"""Build an isolated source update for a Windows node with an existing Maker venv."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]


def build():
    dest = ROOT / "output" / "maker2-studio.zip"
    dest.parent.mkdir(exist_ok=True)
    paths = sorted(
        p
        for p in (ROOT / "maker").rglob("*")
        if p.is_file()
        and p.suffix in {".py", ".md", ".jpg", ".css", ".js", ".json", ".html"}
        and "__pycache__" not in p.parts
    )
    paths.extend(
        ROOT / name
        for name in (
            "pyproject.toml",
            "scripts/windows_setup_maker2.ps1",
            "docs/studio_handoff.md",
            "docs/blender_mcp.md",
            "docs/nano_production.md",
            "docs/video_production_standard.md",
            "AGENTS.md",
        )
    )
    with ZipFile(dest, "w", compression=ZIP_DEFLATED) as z:
        for path in paths:
            z.write(path, path.relative_to(ROOT).as_posix())
        z.writestr(
            "maker2.cmd",
            (ROOT / "scripts/maker2.cmd").read_text().replace("\n", "\r\n"),
        )
        z.write(ROOT / "docs/studio_handoff.md", "README.md")
    with ZipFile(dest) as z:
        assert z.testzip() is None
        assert "maker/maker2/blender_driver.py" in z.namelist()
    signature = sha256(dest.read_bytes()).hexdigest()
    dest.with_suffix(".zip.sha256").write_text(f"{signature}  {dest.name}\n")
    print(dest, signature)


if __name__ == "__main__":
    build()
