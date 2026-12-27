"""Content-addressed media shared between the two render nodes."""

import hashlib
from pathlib import Path


def contained(root: Path, rel: str) -> Path:
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Outside bundle: {rel}")
    return path


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def media_paths(manifest):
    return sorted(
        {clip.media_path for act in manifest.acts for clip in act.video_clips}
    )


def check_media(root, manifest):
    missing = []
    for rel in media_paths(manifest):
        path = contained(root, rel)
        if not path.is_file():
            missing.append(rel)
        elif sha256(path) != Path(rel).stem:
            raise ValueError(f"SHA-256 mismatch: {rel}")
    return missing
