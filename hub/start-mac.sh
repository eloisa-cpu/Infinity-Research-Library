#!/bin/bash
# Opens the Intelligence Hub in preview mode (sample data, no accounts or keys).
#   bash start-mac.sh
# Everything it downloads stays in this folder; delete the folder to remove it all.
set -e
cd "$(dirname "$0")"
T="$PWD/.tools"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) P=aarch64-apple-darwin ;;
  Darwin-x86_64) P=x86_64-apple-darwin ;;
  Linux-x86_64) P=x86_64-unknown-linux-gnu ;;
  Linux-aarch64) P=aarch64-unknown-linux-gnu ;;
  *) echo "This script is for Mac and Linux. See README.md."; exit 1 ;;
esac
trap 'echo; echo "Setup did not finish. Check the internet connection and run the same command again."' ERR
export UV_PYTHON_INSTALL_DIR="$T/python" UV_CACHE_DIR="$T/cache" UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_INSTALL_BIN=0
if [ ! -x "$T/uv" ]; then
  echo "First start: downloading what the Hub needs. This happens once."
  mkdir -p "$T/new"
  curl -fL --progress-bar "https://github.com/astral-sh/uv/releases/latest/download/uv-$P.tar.gz" -o "$T/uv.tar.gz"
  tar -xzf "$T/uv.tar.gz" -C "$T/new" --strip-components 1
  mv "$T/new/uv" "$T/uv"; rm -rf "$T/new" "$T/uv.tar.gz"
fi
if [ ! -f "$T/ready" ] || [ requirements.txt -nt "$T/ready" ]; then
  "$T/uv" venv -q --clear --python 3.12 "$T/venv"
  "$T/uv" pip install --python "$T/venv/bin/python" --only-binary :all: -r requirements.txt
  touch "$T/ready"
fi
trap - ERR
if [ -z "$SSL_CERT_FILE" ]; then
  SSL_CERT_FILE=$("$T/venv/bin/python" -m certifi)
  export SSL_CERT_FILE
fi
exec "$T/venv/bin/python" run.py --sample "$@"
