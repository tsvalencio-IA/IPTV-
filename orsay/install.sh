#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
BASE="https://raw.githubusercontent.com/tsvalencio-IA/IPTV-/orsay-connect-0114/orsay"
DIR="$HOME/thiaguinho-orsay-cloud"
mkdir -p "$DIR/widget"
for f in installer.py widget/index.html widget/config.xml widget/widget.info widget/app.js widget/style.css; do
  curl --fail --location --silent --show-error "$BASE/$f" -o "$DIR/$f.tmp"
  mv "$DIR/$f.tmp" "$DIR/$f"
done
python "$DIR/installer.py" --self-test
exec python "$DIR/installer.py" "$@"
