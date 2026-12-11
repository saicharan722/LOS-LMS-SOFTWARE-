"""Source distribution with a strict allowlist; never package customer data or secrets."""

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def build_archive(root, destination):
    root = Path(root)
    allowed = {
        ".py",
        ".html",
        ".css",
        ".js",
        ".woff2",
        ".svg",
        ".webp",
        ".jpg",
        ".png",
        ".json",
        ".txt",
        ".md",
        ".yaml",
        ".yml",
    }
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=7) as z:
        for name in (
            "manage.py",
            "requirements.txt",
            "requirements.lock",
            "README.md",
            ".env.example",
            "Dockerfile",
            "compose.yaml",
            "API.md",
        ):
            path = root / name
            if path.is_file():
                z.write(path, "lendora-los-lms/" + name)
        for folder in ("lendora", "lending", "fixtures", "templates", "static"):
            for path in sorted((root / folder).rglob("*")):
                if (
                    not path.is_file()
                    or path.is_symlink()
                    or path.suffix.lower() not in allowed
                ):
                    continue
                if any(
                    part.startswith(".")
                    or part in ("__pycache__", "node_modules", "collected-static")
                    for part in path.relative_to(root).parts
                ):
                    continue
                if path.name in ("portal.js", "portal.css"):
                    continue
                z.write(path, "lendora-los-lms/" + str(path.relative_to(root)))
