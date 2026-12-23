#!/usr/bin/env python3
"""Build the Worker of one project: fill the @NAME@ placeholders of worker.mjs and page.mjs with the project settings.

    CLUSTERWARDEN_CONFIG=... python3 web/build.py OUTPUT_FOLDER

OUTPUT_FOLDER is normally <paths.deploy_dir>/worker. wrangler.toml (names and ids of your own Cloudflare account) stays there
and is never written by this program; deploy/wrangler.example.toml shows its form.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "core"))
from settings import T  # noqa: E402

FILES = ("worker.mjs", "page.mjs")


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        (out / name).write_text(T((HERE / name).read_text(encoding="utf-8")), encoding="utf-8")
    return [out / name for name in FILES]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for path in build(sys.argv[1]):
        print(path)
