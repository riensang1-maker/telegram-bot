#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ESBUILD:=esbuild}"
output=${1:-../faustshop-worker.mjs}
image=$(mktemp --suffix=.jpg)
trap 'rm -f "$image" .banner-data.mjs' EXIT
convert ../banner.png -strip -quality 67 "$image"
python3 - "$image" <<'PY'
import base64
import json
from pathlib import Path
import sys
image=base64.b64encode(Path(sys.argv[1]).read_bytes()).decode('ascii')
Path('.banner-data.mjs').write_text('export default '+json.dumps(image)+';\n')
PY
"$ESBUILD" production-entry.mjs --bundle --minify --format=esm --outfile="$output"
