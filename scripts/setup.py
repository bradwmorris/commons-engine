"""Generate private settings once in the launch directory."""
import os
from pathlib import Path
import secrets

path = Path(".env")
if path.is_symlink():
    raise SystemExit("Refusing a settings symlink")
if path.exists():
    print("Keeping existing .env. No changes.")
else:
    owner = path.parent.stat()
    key = secrets.token_hex(32)
    settings = f"""COMPOSE_PROJECT_NAME=engine-{secrets.token_hex(6)}
POSTGRES_PASSWORD={secrets.token_hex(32)}
CFQ_PORT=8787
CFQ_PROJECTS=Storefront,Platform
CFQ_EXAMPLES=1
CFQ_KEYS=team:owner:write:{key}
"""
    os.umask(0o077)
    with path.open("x") as out:
        out.write(settings)
        out.flush()
        if os.getuid() == 0:
            os.fchown(out.fileno(), owner.st_uid, owner.st_gid)
    print("Created private .env. Keep it with this installation.")
