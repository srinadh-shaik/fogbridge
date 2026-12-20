#!/usr/bin/env bash
# Linux x86_64, Python 3.12. Stage only the signed-in passenger experience.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:?Supply an absolute new output directory outside the checkout}
[[ $out = /* && ! -e $out && $(realpath -m "$out") != "$PWD"/* ]]
if compgen -G 'web/.env*' >/dev/null; then
  echo "Build without local web environment files" >&2
  exit 1
fi
(cd web && env -i PATH="$PATH" HOME="$HOME" VITE_API_BASE_URL=/api VITE_RESEARCH_MODE=false VITE_DEMO_OAC=true npm run build)
mkdir "$out"
site="$out/runtime/infra/demo/passenger"
mkdir -p "$site/assets"
cp web/dist/index.html "$site/"
for asset in web/dist/assets/*; do
  [[ -f $asset && ! -L $asset && ${asset##*/} =~ ^[a-zA-Z0-9_-]+-[a-zA-Z0-9_-]{8,}\.(css|js|woff2)$ ]]
  cp "$asset" "$site/assets/"
done
cp infra/demo/{server,signing,oidc}.py "$site/.."
python -m pip install --only-binary=:all: --no-compile --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_34_x86_64 --python-version 3.12 --target "$out/runtime" -r infra/demo/requirements.txt
python -IBS - "$out" <<'PY'
import hashlib,sys,zipfile
from pathlib import Path
root=Path(sys.argv[1])/"runtime"
bundle=root.parent/"site.zip"
with zipfile.ZipFile(bundle,"x",compression=zipfile.ZIP_DEFLATED) as z:
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            name=path.relative_to(root).as_posix()
            if name.startswith("bin/") or name.endswith(".dist-info/RECORD"):
                continue
            info=zipfile.ZipInfo(name,(2000,1,1,0,0,0))
            info.external_attr=0o100644 << 16
            z.writestr(info,path.read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
digest=hashlib.sha256(bundle.read_bytes()).hexdigest()
sys.stdout.write(f"{digest}  site.zip\n")
PY
