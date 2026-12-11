#!/usr/bin/env bash
# Add the Adjutant UI 0.2.8 GitHub Release as an apt source and install it.
# This source installs 0.2.8 only.
# Run as root on Kali / Debian / Ubuntu / Mint:
#   curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/add-repo.sh | sudo bash
# Also install the freebuff agent:
#   curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/add-repo.sh | sudo bash -s -- --freebuff
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root:  sudo $0" >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "apt-get not found. This installer is for Debian-based systems (Kali, Ubuntu, Mint)." >&2
  exit 1
fi

FREEBUFF="ask"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --freebuff) FREEBUFF="yes"; shift ;;
    --no-freebuff) FREEBUFF="no"; shift ;;
    -h|--help)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    *)
      echo "unknown option: $1" >&2
      exit 2
      ;;
  esac
done

LIST=/etc/apt/sources.list.d/adjutant.list
# The v0.2.8 release directory is an apt repo (Packages + .deb as assets).
cat > "$LIST" <<'EOF'
deb [trusted=yes] https://github.com/acequint0/adjutant-ui/releases/download/v0.2.8/ ./
EOF

apt-get update -o Dir::Etc::sourcelist="$LIST" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0
DEBIAN_FRONTEND=noninteractive apt-get install -y adjutant-ui

freebuff_status="not installed"
if [[ "$FREEBUFF" == "ask" && -t 0 ]]; then
  read -r -p "Also install the freebuff agent? [y/N] " reply
  case "$reply" in
    y|Y|yes|YES) FREEBUFF="yes" ;;
    *) FREEBUFF="no" ;;
  esac
elif [[ "$FREEBUFF" == "ask" ]]; then
  FREEBUFF="no"
fi
if [[ "$FREEBUFF" == "yes" ]]; then
  if command -v freebuff >/dev/null 2>&1; then
    echo "freebuff agent is already installed."
    freebuff_status="already installed"
  elif ! command -v npm >/dev/null 2>&1; then
    echo "freebuff agent was not installed: Node.js npm is not on PATH." >&2
    exit 1
  else
    echo "Installing freebuff agent (npm install -g freebuff)"
    if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
      sudo -u "$SUDO_USER" -H npm install -g --no-fund --no-audit freebuff
    else
      npm install -g --no-fund --no-audit freebuff
    fi
    freebuff_status="installed"
  fi
fi

echo
echo "Adjutant UI 0.2.8 installed from GitHub."
echo "apt source: $LIST"
echo "launch:     adjutant"
echo "freebuff:   $freebuff_status"
echo
echo "This apt source installs 0.2.8 only."
echo "To add the freebuff agent later:  npm install -g freebuff"
