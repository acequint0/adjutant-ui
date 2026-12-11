# Adjutant UI 0.2.8 (Linux)

**A.UI** is the short name for Adjutant UI in docs and prompts. The two names are the same product. Commands, files, packages, and desktop launchers stay `adjutant` / `adjutant-ui`.

Linux / Kali fork. Windows lives at [acequint0/adjutant-ui-windows](https://github.com/acequint0/adjutant-ui-windows).

Web command console for Grok Build. `adjutant` opens a local browser window that wraps the Grok TUI in a terminal emulator.

Requires Grok Build for the agent console (`~/.grok/bin/agent`). `adjutant --shell` works without it.

Source: https://github.com/acequint0/adjutant-ui

## Kali Linux — install from GitHub

Pick one.

### 1. Clone the GitHub repo (user install, no root)

These installers install **0.2.8** only.

```bash
sudo apt-get update
sudo apt-get install -y git python3
git clone https://github.com/acequint0/adjutant-ui.git
cd adjutant-ui
git checkout v0.2.8
chmod +x install.sh
./install.sh
```

In a terminal, `./install.sh` asks whether to also install the freebuff agent. Skip the question with `--no-freebuff`, or install it directly:

```bash
./install.sh --freebuff
```

That runs `npm install -g freebuff`. Node.js npm has to be on PATH. Re-running the installer stays on 0.2.8:

```bash
cd ~/adjutant-ui   # or wherever you cloned it
git fetch origin tag v0.2.8
git checkout v0.2.8
./install.sh
```

### 2. One-liner from GitHub

```bash
curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash
```

With the freebuff agent:

```bash
curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/kali-install.sh | bash -s -- --freebuff
```

### 3. Add GitHub as an apt repository

This points apt at the **0.2.8** GitHub Release (Packages index + `.deb`), not at a later release.

```bash
curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/add-repo.sh | sudo bash
```

Also install the freebuff agent:

```bash
curl -fsSL https://raw.githubusercontent.com/acequint0/adjutant-ui/v0.2.8/packaging/add-repo.sh | sudo bash -s -- --freebuff
```

Or by hand:

```bash
echo 'deb [trusted=yes] https://github.com/acequint0/adjutant-ui/releases/download/v0.2.8/ ./' \
  | sudo tee /etc/apt/sources.list.d/adjutant.list
sudo apt-get update
sudo apt-get install -y adjutant-ui
```

That apt source stays on 0.2.8. Add the freebuff agent later with `npm install -g freebuff`.

### 4. Download the `.deb`

```bash
wget https://github.com/acequint0/adjutant-ui/releases/download/v0.2.8/adjutant-ui_0.2.8_all.deb
sudo apt-get install -y ./adjutant-ui_0.2.8_all.deb
```

## Install from this folder (any Debian-based OS)

```bash
cd adjutant-ui
chmod +x install.sh
./install.sh
```

No root needed. Files go to `~/.local`.

Install also copies bundled Grok skills (currently `query-info`) into `~/.grok/skills/`. A prompt that starts with `Query` or `info` is then treated as a capability question, not a command. Uninstall leaves those skills in place.

System-wide:

```bash
sudo ./install.sh --system
```

Build the Debian package locally:

```bash
./packaging/build-deb.sh
sudo apt-get install -y ./dist/adjutant-ui_0.2.8_all.deb
```

## Use

```bash
adjutant            # web console (Grok Build)
adjutant --elevated # sudo -E so adjutant AND Grok run as root
adjutant --imagine  # official Imagine UI on grok.com (4 versions to pick)
adjutant --grok-web # grok.com chat
adjutant --tui      # classic terminal
adjutant --shell    # web console running your shell
adjutant --stop     # shut down the background console
adjutant --status
adjutant --version
```

The console header has **IMAGINE** and **GROK** buttons. Imagine is the original web picker (four variants). Build's `image_gen` tool still writes one local file per call; for art, Adjutant is set to generate four and wait for a pick, or you can jump to grok.com/imagine.

The console has three Grok terminals behind **ALPHA**, **BETA**, and **OMEGA** tabs. Each tab is its own session.

The footer has a **NOPASSWD** toggle. The first click asks to install a separate **Adjutant NOPASSWD** desktop app. After that app is installed, the switch opens it and follows whether passwordless sudo is on or off. Turning passwordless sudo **on** asks for your user password; turning it **off** does not. Under that switch, **NOLOCK** stops the screen locking for this login session only (X screensaver off plus locker inhibit). Turning it off restores idle lock. Logout ends it. A small **UNINSTALL NOPASSWD** footer link removes only that utility. The footer also has a **LLAMAFILE** button. The llamafile button's first click starts `~/llamafile-pentest/run.sh` if nothing is listening on `127.0.0.1:8080`, flips the console green, and wraps that UI. Later clicks just bring that session back (llamafile stays running). Click the button again while it is showing to return to the Grok terminal. Override with `ADJUTANT_LLAMAFILE` / `ADJUTANT_LLAMAFILE_ROOT` if needed.

The footer **Coding agent** button sits beside LLAMAFILE. It opens two choices. **Grok (adjutant)** is the default and keeps this red console around Grok Build. **Adjutant FB** turns the console blue and wraps the `freebuff` CLI in the same terminal sessions. Install can add that agent up front with `--freebuff`. If it is still missing, the first Adjutant FB selection runs `npm install -g freebuff`. Later launches remember the choice. Override the binary with `ADJUTANT_FREEBUFF`.

Extra arguments are forwarded to Grok: `adjutant -c`, `adjutant -- "fix the bug"`.

The console listens on **0.0.0.0:4747** (all interfaces) so other machines on the LAN can open it in a browser. The NOPASSWD utility listens on **4748**. Bind localhost-only with `ADJUTANT_BIND=127.0.0.1`.

Install binds **Super+T** (Meta+T) to the web console when that shortcut is free. If Super+T is already used, the installer leaves it alone.

## Versions

| Version | Notes |
|---|---|
| **0.2.8** | Coding agent picker: Grok (adjutant) or Adjutant FB. Installers install 0.2.8 only. `--freebuff` also runs `npm install -g freebuff`. |
| 0.2.7 | `adjutant --elevated` re-execs with `sudo -E` so Adjutant and Grok run as root. Will not attach to an unelevated console. NOPASSWD utility **NOLOCK** toggle inhibits screen lock for this login. Console and utility listen on all interfaces (`0.0.0.0`); local URLs still use `127.0.0.1`. Windows fork: [adjutant-ui-windows](https://github.com/acequint0/adjutant-ui-windows). |
| 0.2.6 | ALPHA / BETA / OMEGA tabs, each with its own Grok terminal. NOPASSWD enable requires your password; disable does not. NOPASSWD utility window is half size. |
| 0.2.5 | Grok's TUI inside Adjutant uses the Adjutant red HUD palette (16-color remap; does not change Grok outside Adjutant). |
| 0.2.4 | First NOPASSWD click offers a separate desktop app. After install, the switch opens that app and mirrors its on/off state. |
| 0.2.3 | Footer **NOPASSWD** toggle turns passwordless sudo on and off for the current user. |
| 0.2.2 | Installer binds **Super+T** to the Adjutant UI when that shortcut is not already taken (XFCE, Cinnamon, GNOME, MATE, KDE). |
| 0.2.1 | User install writes `export PATH="$HOME/.local/bin:$PATH"` into `~/.bashrc` so `adjutant` works in new shells. |
| 0.2.0 | Footer **LLAMAFILE** button. First click starts the local llamafile at `127.0.0.1:8080` and wraps it in a green console. Later clicks bring that session back. |
| 0.1.0 | First Kali/Debian release: web terminal, IMAGINE / GROK buttons, HUD, `--shell`, `--tui`. |

## Sound clip

Replace `~/.local/share/adjutant/adjutant-online.wav` with any 16-bit PCM WAV. The boot sequence plays it automatically.
