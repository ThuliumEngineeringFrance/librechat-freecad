"""Files exposed by the local, public-fixture-only demonstration."""

from pathlib import Path


DOWNLOAD_HOST = "127.0.0.1"
DOWNLOAD_PORT = 8765
BOX_DOWNLOADS = {
    "stl": ("demo-box.stl", "model/stl"),
    "step": ("demo-box.step", "model/step"),
    "fcstd": ("demo-box.FCStd", "application/octet-stream"),
}
ROUTE_PREFIX = "/downloads/"


def downloadable(path: Path) -> bool:
    try:
        return not path.is_symlink() and path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def downloads(data_dir: Path, base_url: str = f"http://{DOWNLOAD_HOST}:{DOWNLOAD_PORT}") -> dict:
    if not all(downloadable(data_dir / filename) for filename, _ in BOX_DOWNLOADS.values()):
        return {
            "status": "unavailable",
            "message": "Les fichiers de démonstration ne sont pas encore générés.",
        }
    return {
        "status": "ready",
        "summary": "Boîte de démonstration de 20 × 15 × 10 mm",
        "downloads": {
            format_name: {
                "filename": filename,
                "url": f"{base_url}{ROUTE_PREFIX}{filename}",
            }
            for format_name, (filename, _) in BOX_DOWNLOADS.items()
        },
    }
