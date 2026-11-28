"""Writes small placeholder zips for the practice Terraform apply on the AWS emulator (docs/AWS_EMULATOR.md):
build/emulator-packages/app.zip, migrator.zip and renderer.zip, each holding one stub module per handler.

Why not the real zips: the emulator refuses any request body over 16 MB (our app.zip is about 43 MB), and it runs
Lambda code in its own Python, which cannot load our compiled libraries, so the real code would not run there anyway.
The real zips are checked by make build / make renderer-zip and on the first staging deploy.

    python3 scripts/emulator_packages.py
"""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "emulator-packages"
STUB = 'def handler(event, context):\n    return {"stub": True, "note": "emulator placeholder, not Kartaa code"}\n'
# zip name -> the handler modules infra/modules/stack names for it
PACKAGES = {
    "app.zip": ["app/api.py", "app/worker.py", "app/mailer.py", "app/retention.py"],
    "migrator.zip": ["migrator/handler.py"],
    "renderer.zip": ["renderer/handler.py"],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, modules in PACKAGES.items():
        with zipfile.ZipFile(OUT / name, "w", zipfile.ZIP_DEFLATED) as z:
            for package in sorted({m.split("/")[0] for m in modules}):
                z.writestr(f"{package}/__init__.py", "")
            for module in modules:
                z.writestr(module, STUB)
        print(f"wrote {OUT / name}")


if __name__ == "__main__":
    main()
