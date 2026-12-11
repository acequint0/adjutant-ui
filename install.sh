#!/usr/bin/env bash
# Install Adjutant UI 0.2.8 on Debian-based systems
# (Debian, Ubuntu, Linux Mint, Kali Linux).
# This script only installs 0.2.8.
# Usage:
#   ./install.sh              # user install to ~/.local  (no root)
#   ./install.sh --prefix DIR
#   sudo ./install.sh --system   # /usr/local
#   ./install.sh --freebuff      # also npm install -g freebuff
#   ./install.sh --no-freebuff   # do not ask and do not install freebuff
set -euo pipefail

cd "$(dirname "$0")"
VERSION="$(tr -d '[:space:]' < VERSION 2>/dev/null || true)"
if [[ "$VERSION" != "0.2.8" ]]; then
  echo "This installer only installs Adjutant UI 0.2.8 (VERSION is '${VERSION:-missing}')." >&2
  exit 1
fi
SYSTEM=0
PREFIX="${PREFIX:-}"
FREEBUFF="ask"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --system) SYSTEM=1; shift ;;
    --prefix) PREFIX="$2"; shift 2 ;;
    --freebuff) FREEBUFF="yes"; shift ;;
    --no-freebuff) FREEBUFF="no"; shift ;;
    -h|--help)
      sed -n '2,11p' "$0"
      exit 0
      ;;
    *)
      echo "unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$PREFIX" ]]; then
  if [[ "$SYSTEM" -eq 1 ]]; then
    PREFIX="/usr/local"
  else
    PREFIX="${HOME}/.local"
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required. On Debian/Ubuntu/Mint:" >&2
  echo "  sudo apt-get install -y python3 xdg-utils" >&2
  exit 1
fi

AGENT=""
if [[ -n "${ADJUTANT_AGENT:-}" && -x "${ADJUTANT_AGENT}" ]]; then
  AGENT="$ADJUTANT_AGENT"
elif [[ -x "${HOME}/.grok/bin/agent" ]]; then
  AGENT="${HOME}/.grok/bin/agent"
elif command -v agent >/dev/null 2>&1; then
  AGENT="$(command -v agent)"
elif command -v grok >/dev/null 2>&1; then
  AGENT="$(command -v grok)"
fi

if [[ -z "$AGENT" ]]; then
  echo "Note: Grok Build is not installed for this user yet."
  echo "Adjutant UI will still install. The agent console needs ~/.grok/bin/agent;"
  echo "adjutant --shell works without it."
  echo
fi

SHARE="${PREFIX}/share/adjutant-ui"
BIN="${PREFIX}/bin"
APP="${PREFIX}/share/applications"
ICON="${PREFIX}/share/icons/hicolor/scalable/apps"

mkdir -p "$SHARE" "$BIN" "$APP" "$ICON"
rm -rf "$SHARE/www"
cp -a server.py VERSION www "$SHARE/"
chmod 755 "$SHARE/server.py"
if [[ -d sudo_app ]]; then
  rm -rf "$SHARE/sudo_app"
  cp -a sudo_app "$SHARE/"
fi
_grok_home=""
if [[ -d skills ]]; then
  rm -rf "$SHARE/skills"
  cp -a skills "$SHARE/"
  _grok_home="$HOME"
  if [[ "$(id -u)" -eq 0 && -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
    _grok_home="$(getent passwd "$SUDO_USER" | cut -d: -f6 || true)"
  fi
  if [[ -n "${_grok_home}" ]]; then
    mkdir -p "${_grok_home}/.grok/skills"
    cp -a skills/. "${_grok_home}/.grok/skills/"
    if [[ "$(id -u)" -eq 0 && -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
      chown -R "${SUDO_USER}:${SUDO_USER}" "${_grok_home}/.grok/skills" 2>/dev/null || true
    fi
    echo "Installed Grok skills into ${_grok_home}/.grok/skills"
  fi
fi
if [[ -f packaging/install-sudo-app.sh ]]; then
  install -m 0755 packaging/install-sudo-app.sh "$SHARE/install-sudo-app.sh"
fi
if [[ -f packaging/uninstall-sudo-app.sh ]]; then
  install -m 0755 packaging/uninstall-sudo-app.sh "$SHARE/uninstall-sudo-app.sh"
fi
if [[ -f packaging/sudo-askpass.sh ]]; then
  install -m 0755 packaging/sudo-askpass.sh "$SHARE/sudo-askpass.sh"
fi
if [[ -f packaging/sudo-switch.sh ]]; then
  install -m 0755 packaging/sudo-switch.sh "$SHARE/sudo-switch.sh"
  if [[ "$(id -u)" -ne 0 ]] && command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
    sudo -n mkdir -p /usr/local/lib/adjutant-ui
    sudo -n install -m 0755 -o root -g root packaging/sudo-switch.sh /usr/local/lib/adjutant-ui/sudo-switch
    _user="$(id -un)"
    _path="/usr/local/lib/adjutant-ui/sudo-switch"
    _tmp="$(mktemp)"
    printf '# Managed by Adjutant UI. Do not edit.\n%s ALL=(root) NOPASSWD: %s status, %s off\n%s ALL=(root) PASSWD: %s on\n' \
      "$_user" "$_path" "$_path" "$_user" "$_path" >"$_tmp"
    chmod 600 "$_tmp"
    if visudo -c -f "$_tmp" >/dev/null 2>&1; then
      sudo -n install -m 0440 -o root -g root "$_tmp" /etc/sudoers.d/zz-adjutant-switch
      echo "Installed sudo NOPASSWD toggle helper."
    fi
    rm -f "$_tmp"
  else
    echo "Note: sudo toggle helper needs one passwordless sudo to install; the UI can retry later."
  fi
fi

cat > "$BIN/adjutant" <<EOF
#!/usr/bin/env bash
export ADJUTANT_UI_ROOT="${SHARE}"
exec python3 "\${ADJUTANT_UI_ROOT}/server.py" "\$@"
EOF
chmod 755 "$BIN/adjutant"

# Hotkey launcher: raise an existing Adjutant window, otherwise open the UI.
cat > "$BIN/adjutant-ui" <<EOF
#!/usr/bin/env bash
set -euo pipefail
ADJUTANT="${BIN}/adjutant"
if command -v wmctrl >/dev/null 2>&1; then
  if wmctrl -l | grep -qE '[[:space:]]ADJUTANT\$'; then
    wmctrl -F -a ADJUTANT
    exit 0
  fi
fi
exec "\$ADJUTANT" --web
EOF
chmod 755 "$BIN/adjutant-ui"

cp www/icons/adjutant.svg "$ICON/adjutant.svg"

cat > "$APP/adjutant.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Adjutant
Comment=Grok Build command console
Exec=${BIN}/adjutant --web
Icon=${ICON}/adjutant.svg
Terminal=false
Categories=Development;Utility;
Keywords=grok;agent;terminal;adjutant;
StartupNotify=true
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${PREFIX}/share/applications" >/dev/null 2>&1 || true
fi

# Keep existing user sound clip; only seed a default if missing.
CLIP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/adjutant"
mkdir -p "$CLIP_DIR"
if [[ ! -f "$CLIP_DIR/adjutant-online.wav" && -f "$HOME/.local/share/adjutant/adjutant-online.wav" ]]; then
  :
fi

# Super+T (Meta+T) opens Adjutant when that shortcut is free.
HOTKEY_STATE="${XDG_DATA_HOME:-$HOME/.local/share}/adjutant/hotkey"
HOTKEY_CMD="${BIN}/adjutant-ui"

is_our_hotkey_cmd() {
  local cmd="${1:-}"
  [[ "$cmd" == *adjutant* ]]
}

accel_has_super_t() {
  printf '%s' "${1:-}" | grep -Fq "'<Super>t'"
}

ensure_session_bus() {
  if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" && -S "/run/user/$(id -u)/bus" ]]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
  fi
  if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    export DISPLAY="${DISPLAY:-:0}"
  fi
}

detect_desktop() {
  local d
  d="$(printf '%s %s %s' "${XDG_CURRENT_DESKTOP:-}" "${DESKTOP_SESSION:-}" "${GDMSESSION:-}" | tr '[:upper:]' '[:lower:]')"
  case "$d" in
    *cinnamon*) echo cinnamon ;;
    *xfce*) echo xfce ;;
    *mate*) echo mate ;;
    *kde*|*plasma*) echo kde ;;
    *gnome*|*ubuntu*|*pop*) echo gnome ;;
    *)
      if command -v xfconf-query >/dev/null 2>&1 && [[ -d "${HOME}/.config/xfce4" ]]; then
        echo xfce
      elif command -v gsettings >/dev/null 2>&1 && gsettings list-schemas 2>/dev/null | grep -qx org.cinnamon.desktop.keybindings; then
        echo cinnamon
      elif command -v gsettings >/dev/null 2>&1 && gsettings list-schemas 2>/dev/null | grep -qx org.gnome.settings-daemon.plugins.media-keys; then
        echo gnome
      else
        echo unknown
      fi
      ;;
  esac
}

write_hotkey_state() {
  mkdir -p "$(dirname "$HOTKEY_STATE")"
  cat > "$HOTKEY_STATE" <<EOF
desktop=$1
command=$HOTKEY_CMD
binding=<Super>t
extra=${2:-}
EOF
}

bind_hotkey_xfce() {
  command -v xfconf-query >/dev/null 2>&1 || return 1
  local ch=xfce4-keyboard-shortcuts p cmd
  for p in \
    "/commands/custom/<Super>t" \
    "/commands/default/<Super>t" \
    "/xfwm4/custom/<Super>t" \
    "/xfwm4/default/<Super>t"
  do
    cmd="$(xfconf-query -c "$ch" -p "$p" 2>/dev/null || true)"
    if [[ -n "$cmd" ]]; then
      if is_our_hotkey_cmd "$cmd"; then
        xfconf-query -c "$ch" -n -t string -p "/commands/custom/<Super>t" -s "$HOTKEY_CMD"
        write_hotkey_state xfce "/commands/custom/<Super>t"
        echo "Super+T already opened Adjutant; updated it to ${HOTKEY_CMD}"
        return 0
      fi
      echo "Note: Super+T is already bound (${p} -> ${cmd}); left it unchanged."
      return 0
    fi
  done
  xfconf-query -c "$ch" -n -t string -p "/commands/custom/<Super>t" -s "$HOTKEY_CMD"
  write_hotkey_state xfce "/commands/custom/<Super>t"
  echo "Bound Super+T to ${HOTKEY_CMD}"
}

gsettings_super_t_taken() {
  local out
  out="$(gsettings list-recursively 2>/dev/null | grep -F "'<Super>t'" || true)"
  [[ -n "$out" ]]
}

bind_hotkey_gnome() {
  command -v gsettings >/dev/null 2>&1 || return 1
  local schema=org.gnome.settings-daemon.plugins.media-keys
  gsettings list-schemas 2>/dev/null | grep -qx "$schema" || return 1
  local rel=org.gnome.settings-daemon.plugins.media-keys.custom-keybinding
  local prefix=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/
  local list i path binding command n next
  list="$(gsettings get "$schema" custom-keybindings 2>/dev/null || echo "@as []")"
  i=0
  while [[ $i -lt 32 ]]; do
    path="${prefix}custom${i}/"
    if printf '%s' "$list" | grep -Fq "$path"; then
      binding="$(gsettings get "${rel}:${path}" binding 2>/dev/null || true)"
      command="$(gsettings get "${rel}:${path}" command 2>/dev/null || true)"
      command="${command#\'}"; command="${command%\'}"
      if accel_has_super_t "$binding" || [[ "$binding" == "'<Super>t'" ]]; then
        if is_our_hotkey_cmd "$command"; then
          gsettings set "${rel}:${path}" name "Adjutant"
          gsettings set "${rel}:${path}" command "$HOTKEY_CMD"
          gsettings set "${rel}:${path}" binding "<Super>t"
          write_hotkey_state gnome "$path"
          echo "Super+T already opened Adjutant; updated it to ${HOTKEY_CMD}"
          return 0
        fi
        echo "Note: Super+T is already bound (${command}); left it unchanged."
        return 0
      fi
    fi
    i=$((i + 1))
  done
  if gsettings_super_t_taken; then
    echo "Note: Super+T is already bound; left it unchanged."
    return 0
  fi
  next=""
  i=0
  while [[ $i -lt 32 ]]; do
    path="${prefix}custom${i}/"
    if ! printf '%s' "$list" | grep -Fq "$path"; then
      next="$path"
      n="custom${i}"
      break
    fi
    i=$((i + 1))
  done
  [[ -n "$next" ]] || return 1
  if [[ "$list" == "@as []" || "$list" == "[]" ]]; then
    gsettings set "$schema" custom-keybindings "['${next}']"
  else
    list="${list%]}"
    gsettings set "$schema" custom-keybindings "${list}, '${next}']"
  fi
  gsettings set "${rel}:${next}" name "Adjutant"
  gsettings set "${rel}:${next}" command "$HOTKEY_CMD"
  gsettings set "${rel}:${next}" binding "<Super>t"
  write_hotkey_state gnome "$next"
  echo "Bound Super+T to ${HOTKEY_CMD}"
}

bind_hotkey_cinnamon() {
  command -v gsettings >/dev/null 2>&1 || return 1
  gsettings list-schemas 2>/dev/null | grep -qx org.cinnamon.desktop.keybindings || return 1
  local rel=org.cinnamon.desktop.keybindings.custom-keybinding
  local prefix=/org/cinnamon/desktop/keybindings/custom-keybindings/
  local list i path binding command n next
  list="$(gsettings get org.cinnamon.desktop.keybindings custom-list 2>/dev/null || echo "@as []")"
  i=0
  while [[ $i -lt 32 ]]; do
    n="custom${i}"
    path="${prefix}${n}/"
    if printf '%s' "$list" | grep -Fq "'${n}'"; then
      binding="$(gsettings get "${rel}:${path}" binding 2>/dev/null || true)"
      command="$(gsettings get "${rel}:${path}" command 2>/dev/null || true)"
      command="${command#\'}"; command="${command%\'}"
      if accel_has_super_t "$binding"; then
        if is_our_hotkey_cmd "$command"; then
          gsettings set "${rel}:${path}" name "Adjutant"
          gsettings set "${rel}:${path}" command "$HOTKEY_CMD"
          gsettings set "${rel}:${path}" binding "['<Super>t']"
          write_hotkey_state cinnamon "$n"
          echo "Super+T already opened Adjutant; updated it to ${HOTKEY_CMD}"
          return 0
        fi
        echo "Note: Super+T is already bound (${command}); left it unchanged."
        return 0
      fi
    fi
    i=$((i + 1))
  done
  if gsettings_super_t_taken; then
    echo "Note: Super+T is already bound; left it unchanged."
    return 0
  fi
  next=""
  i=0
  while [[ $i -lt 32 ]]; do
    n="custom${i}"
    if ! printf '%s' "$list" | grep -Fq "'${n}'"; then
      next="$n"
      break
    fi
    i=$((i + 1))
  done
  [[ -n "$next" ]] || return 1
  path="${prefix}${next}/"
  if [[ "$list" == "@as []" || "$list" == "[]" ]]; then
    gsettings set org.cinnamon.desktop.keybindings custom-list "['${next}']"
  else
    list="${list%]}"
    gsettings set org.cinnamon.desktop.keybindings custom-list "${list}, '${next}']"
  fi
  gsettings set "${rel}:${path}" name "Adjutant"
  gsettings set "${rel}:${path}" command "$HOTKEY_CMD"
  gsettings set "${rel}:${path}" binding "['<Super>t']"
  write_hotkey_state cinnamon "$next"
  echo "Bound Super+T to ${HOTKEY_CMD}"
}

bind_hotkey_mate() {
  command -v dconf >/dev/null 2>&1 || return 1
  local base=/org/mate/desktop/keybindings/ i name binding command next
  i=0
  while [[ $i -lt 32 ]]; do
    name="custom${i}"
    binding="$(dconf read "${base}${name}/binding" 2>/dev/null || true)"
    command="$(dconf read "${base}${name}/action" 2>/dev/null || true)"
    command="${command#\'}"; command="${command%\'}"
    if accel_has_super_t "$binding" || [[ "$binding" == "'<Super>t'" ]]; then
      if is_our_hotkey_cmd "$command"; then
        dconf write "${base}${name}/name" "'Adjutant'"
        dconf write "${base}${name}/action" "'${HOTKEY_CMD}'"
        dconf write "${base}${name}/binding" "'<Super>t'"
        write_hotkey_state mate "$name"
        echo "Super+T already opened Adjutant; updated it to ${HOTKEY_CMD}"
        return 0
      fi
      echo "Note: Super+T is already bound (${command}); left it unchanged."
      return 0
    fi
    i=$((i + 1))
  done
  next=""
  i=0
  while [[ $i -lt 32 ]]; do
    name="custom${i}"
    if [[ -z "$(dconf read "${base}${name}/binding" 2>/dev/null || true)" ]]; then
      next="$name"
      break
    fi
    i=$((i + 1))
  done
  [[ -n "$next" ]] || return 1
  dconf write "${base}${next}/name" "'Adjutant'"
  dconf write "${base}${next}/action" "'${HOTKEY_CMD}'"
  dconf write "${base}${next}/binding" "'<Super>t'"
  write_hotkey_state mate "$next"
  echo "Bound Super+T to ${HOTKEY_CMD}"
}

bind_hotkey_kde() {
  local cfg="${HOME}/.config/kglobalshortcutsrc"
  mkdir -p "$(dirname "$cfg")"
  if [[ -f "$cfg" ]] && grep -Eq '(^|[=,])Meta\+T(,|$)' "$cfg"; then
    if grep -E '(^|[=,])Meta\+T(,|$)' "$cfg" | grep -qi adjutant; then
      echo "Super+T (Meta+T) already opens Adjutant; left it unchanged."
      write_hotkey_state kde kglobalshortcutsrc
      return 0
    fi
    echo "Note: Super+T (Meta+T) is already bound; left it unchanged."
    return 0
  fi
  if [[ -f "$cfg" ]] && grep -q '^\[adjutant.desktop\]' "$cfg"; then
    :
  else
    {
      echo
      echo "[adjutant.desktop]"
      echo "_k_friendly_name=Adjutant"
      echo "_launch=Meta+T,none,Adjutant"
    } >> "$cfg"
  fi
  write_hotkey_state kde kglobalshortcutsrc
  echo "Bound Super+T (Meta+T) to ${HOTKEY_CMD}"
}

bind_super_t() {
  if [[ "$(id -u)" -eq 0 ]]; then
    echo "Note: skipped Super+T binding for root. Run ./install.sh as your desktop user to bind it."
    return 0
  fi
  ensure_session_bus
  local de
  de="$(detect_desktop)"
  case "$de" in
    xfce) bind_hotkey_xfce ;;
    gnome) bind_hotkey_gnome ;;
    cinnamon) bind_hotkey_cinnamon ;;
    mate) bind_hotkey_mate ;;
    kde) bind_hotkey_kde ;;
    *)
      echo "Note: could not detect a supported desktop; Super+T was not bound."
      return 0
      ;;
  esac
}

bind_super_t || echo "Note: could not bind Super+T (desktop shortcut setup failed)."

# Persist the user-install bin dir on PATH for interactive bash shells.
if [[ "$SYSTEM" -eq 0 ]]; then
  BASHRC="${HOME}/.bashrc"
  MARKER_BEGIN="# >>> adjutant-ui >>>"
  MARKER_END="# <<< adjutant-ui <<<"
  if [[ -n "${HOME:-}" ]]; then
    touch "$BASHRC"
    if ! grep -Fq "$MARKER_BEGIN" "$BASHRC"; then
      if [[ "$BIN" == "${HOME}/.local/bin" ]]; then
        PATH_EXPR='$HOME/.local/bin'
      else
        PATH_EXPR="$BIN"
      fi
      {
        echo
        echo "$MARKER_BEGIN"
        echo "export PATH=\"${PATH_EXPR}:\$PATH\""
        echo "$MARKER_END"
      } >> "$BASHRC"
      echo
      echo "Added ${BIN} to PATH in ~/.bashrc"
    fi
  fi
fi

case ":$PATH:" in
  *":${BIN}:"*) ;;
  *)
    echo
    echo "Note: ${BIN} is not on your PATH in this shell."
    echo "Open a new terminal, or run:  export PATH=\"${BIN}:\$PATH\""
    ;;
esac

freebuff_status="not installed"
install_freebuff_agent() {
  if command -v freebuff >/dev/null 2>&1; then
    echo "freebuff agent is already installed."
    freebuff_status="already installed"
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "freebuff agent was not installed: Node.js npm is not on PATH." >&2
    echo "Install Node.js, then re-run: ./install.sh --freebuff" >&2
    return 1
  fi
  echo "Installing freebuff agent (npm install -g freebuff)"
  if [[ "$(id -u)" -eq 0 && -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
    sudo -u "$SUDO_USER" -H npm install -g --no-fund --no-audit freebuff
  else
    npm install -g --no-fund --no-audit freebuff
  fi
  freebuff_status="installed"
}

if [[ "$FREEBUFF" == "ask" ]]; then
  if [[ -t 0 ]]; then
    read -r -p "Also install the freebuff agent? [y/N] " reply
    case "$reply" in
      y|Y|yes|YES) FREEBUFF="yes" ;;
      *) FREEBUFF="no" ;;
    esac
  else
    FREEBUFF="no"
  fi
fi
if [[ "$FREEBUFF" == "yes" ]]; then
  install_freebuff_agent
fi

echo
echo "Adjutant UI ${VERSION} installed."
echo "  command : ${BIN}/adjutant"
echo "  files   : ${SHARE}"
echo "  grok    : ${AGENT:-not found (install Grok Build for the agent console)}"
echo "  freebuff: ${freebuff_status}"
if [[ -n "${_grok_home}" && -d "${_grok_home}/.grok/skills/query-info" ]]; then
  echo "  skills  : ${_grok_home}/.grok/skills (query-info)"
fi
echo
echo "Launch:  adjutant"
echo "Imagine: adjutant --imagine"
echo "Classic: adjutant --tui"
echo "Stop:    adjutant --stop"
echo
echo "This installer only installs Adjutant UI 0.2.8."
echo "Kali / another Debian machine — clone this version from GitHub:"
echo "  git clone https://github.com/acequint0/adjutant-ui.git"
echo "  cd adjutant-ui && git checkout v0.2.8 && ./install.sh"
echo "  ./install.sh --freebuff    # also install the freebuff agent"
echo
echo "Or one-liner:"
echo "  curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash"
echo "  curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash -s -- --freebuff"
