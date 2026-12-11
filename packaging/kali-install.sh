#!/usr/bin/env bash
# Install Adjutant UI 0.2.8 from GitHub on Kali / Debian / Ubuntu / Mint.
# This script only installs v0.2.8.
#
# User install (no root):
#   curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash
#
# Also install the freebuff agent:
#   curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash -s -- --freebuff
#
# System-wide:
#   curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | sudo bash -s -- --system
set -euo pipefail

REPO="${ADJUTANT_REPO:-https://github.com/acequint0/adjutant-ui.git}"
REF="v0.2.8"
SRC="${ADJUTANT_SRC:-${HOME}/src/adjutant-ui}"
SYSTEM=0
PREFIX=""
FREEBUFF_ARGS=()

if [[ -n "${ADJUTANT_REF:-}" && "${ADJUTANT_REF}" != "v0.2.8" ]]; then
  echo "This installer only installs Adjutant UI v0.2.8 (refused ${ADJUTANT_REF})." >&2
  exit 1
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --system) SYSTEM=1; shift ;;
    --prefix) PREFIX="$2"; shift 2 ;;
    --ref)
      if [[ "$2" != "v0.2.8" ]]; then
        echo "This installer only installs Adjutant UI v0.2.8 (refused $2)." >&2
        exit 1
      fi
      shift 2
      ;;
    --src) SRC="$2"; shift 2 ;;
    --freebuff) FREEBUFF_ARGS+=(--freebuff); shift ;;
    --no-freebuff) FREEBUFF_ARGS+=(--no-freebuff); shift ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *)
      echo "unknown option: $1" >&2
      exit 2
      ;;
  esac
done

need_pkg() {
  command -v "$1" >/dev/null 2>&1
}

if ! need_pkg python3 || ! need_pkg git; then
  if command -v apt-get >/dev/null 2>&1; then
    echo "Installing git and python3..."
    if [[ "$(id -u)" -eq 0 ]]; then
      apt-get update -qq
      DEBIAN_FRONTEND=noninteractive apt-get install -y git python3
    else
      echo "Need git and python3. On Kali:" >&2
      echo "  sudo apt-get update && sudo apt-get install -y git python3" >&2
      exit 1
    fi
  else
    echo "git and python3 are required." >&2
    exit 1
  fi
fi

mkdir -p "$(dirname "$SRC")"
if [[ -d "$SRC/.git" ]]; then
  git -C "$SRC" fetch --depth 1 origin "tag" "$REF"
  git -C "$SRC" checkout --force "$REF"
else
  git clone --branch "$REF" --depth 1 "$REPO" "$SRC"
fi

got="$(tr -d '[:space:]' < "$SRC/VERSION" 2>/dev/null || true)"
if [[ "$got" != "0.2.8" ]]; then
  echo "Refused to install: $SRC/VERSION is '${got:-missing}', and this installer only installs 0.2.8." >&2
  exit 1
fi

args=()
if [[ "$SYSTEM" -eq 1 ]]; then
  args+=(--system)
fi
if [[ -n "$PREFIX" ]]; then
  args+=(--prefix "$PREFIX")
fi
if [[ ${#FREEBUFF_ARGS[@]} -gt 0 ]]; then
  args+=("${FREEBUFF_ARGS[@]}")
fi

chmod +x "$SRC/install.sh"
"$SRC/install.sh" "${args[@]}"

echo
echo "Adjutant UI 0.2.8 is installed from $REPO ($REF)."
echo "This installer only installs v0.2.8."
echo "To also install the freebuff agent:"
echo "  $SRC/install.sh --freebuff"
