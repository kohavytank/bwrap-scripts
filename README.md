# Requirements
- Python 3.12 or later
- [`bwrap`](https://github.com/containers/bubblewrap) (package `bubblewrap`)
  and [`xdg-dbus-proxy`](https://github.com/flatpak/xdg-dbus-proxy)
- [`pasta`](https://passt.top) (package `passt`) and `ip` (iproute2), for the
  `internet` and `lan` network modes

# `bwrap-steam`
`bwrap` wrapper for games launched with Steam

```sh
bwrap-steam [additional bwrap options...] <command to execute...>
```

## Usage
Set the _Launch Options_ of your game to:
```sh
bwrap-steam %command%
```

# `bwrap-umu`
`bwrap` wrapper for games launched with [UMU](https://github.com/Open-Wine-Components/umu-launcher)

```sh
bwrap-umu [additional bwrap options...] <command to execute...>
```

## Usage
Make the launcher run `umu-run` through the wrapper, e.g.:
```sh
bwrap-umu umu-run <game executable>
```
Typically that means adding `bwrap-umu` as a wrapper command in the
launcher's settings for the game.

The wrapper reads these variables, set by the launcher:

Environment variable | Description | Set by _Heroic_ | Set by _Faugus_
:-:|:--|:-:|:-:
`STEAM_COMPAT_INSTALL_PATH` | Path to the installation directory of the game | ⚠️ | ❌
`WINEPREFIX` | Path to the Wine prefix used by the game | ✅ | ✅
`PROTONPATH` | Path to the installation directory of Proton | ✅ | ✅

> [!WARNING]
> _Heroic_ sets `STEAM_COMPAT_INSTALL_PATH` only for games installed from a
> store (Epic, GOG, Amazon, Zoom), not for games added manually ("Add Game"),
> and _Faugus Launcher_ never sets it. For those games, if the installation
> directory is outside the `WINEPREFIX`, set `STEAM_COMPAT_INSTALL_PATH` in the
> game's environment variables, or the game can't see its own files:
> `umu-run` falls back to the executable's directory, but only inside the
> sandbox, too late for the wrapper to bind it.

# Sandbox
These notes apply to both `bwrap-steam` and `bwrap-umu`.

Variable | Description
:-:|:--
`BWRAP_NETWORK` | `internet` (default): IPv4 internet only, the host and the LAN are blocked. `lan`: internet (IPv4 and IPv6) and LAN, the host is blocked. `none`: no network. `host`: share the host network (insecure).

## Network
In the `internet` and `lan` modes the game runs in its own network namespace
behind `pasta`, with no port forwarded in either direction. The host is
blocked by its loopback and its interface addresses at launch; a router
forwarding its public address back to the host (hairpin NAT) is not covered.
The `internet` mode disables IPv6, as IPv6 LAN addresses are global and can't
be told apart from the internet.

## Display
> [!CAUTION]
> **X11 is not isolated.** X11 doesn't isolate its clients from each other:
> any of them can log keys, read the screen and type into other windows (e.g.
> a terminal). The game gets the host X server (the whole `/tmp/.X11-unix` and
> `/tmp/.ICE-unix`, and the Xauthority file) and the host's Wayland sockets.

## Files
Writable host paths that remain shared between all sandboxed games:
- the protonfixes and winetricks caches (`~/.cache/protonfixes`,
  `~/.cache/winetricks`);
- the shader caches (Mesa, RADV, NVIDIA), in `~/.cache/bwrap-sandbox`: kept
  apart from the host's, so they can't reach host apps, but a game could
  poison another sandboxed game's;
- `bwrap-umu`: the UMU runtime (`~/.local/share/umu`, `~/.cache/umu`). Don't
  run `umu-run` outside the sandbox, or a compromised game could plant code
  there that runs unsandboxed;
- `bwrap-steam`: the folders listed in `STEAM_COMPAT_MOUNTS`.

`bwrap-steam` also binds the game's Steam shader cache
(`STEAM_COMPAT_SHADER_PATH`) writable, which the Steam client itself
processes outside the sandbox (shader pre-caching).

Besides these, each game can write to its own install directory and Wine
prefix (`STEAM_COMPAT_DATA_PATH`, `WINEPREFIX`). The Steam client, the Steam
Linux runtimes and Proton are read-only.

## Devices
- GPUs: `/dev/dri` and `/dev/nvidia*`.
- Audio: `/dev/snd`, the PulseAudio socket and the PipeWire socket
  (`$PIPEWIRE_REMOTE`, never a privileged `*-manager` one). Like any audio
  client, **the game can record from the microphone**.
- Input: `/dev/input` is bound only if all the readable event devices are
  joysticks. Otherwise (e.g. as a member of the `input` group) only the
  joysticks are bound, one by one, so keyboards can't be logged, and
  controllers plugged in later aren't seen until the game restarts.
- `/dev/hugepages` and `/dev/ntsync`, if present.

## D-Bus
Only harmless XDG Desktop Portal interfaces are reachable on the session bus
(Settings, Inhibit, GameMode, Realtime, network/power/memory monitors, proxy
resolver). The portal can't tell this sandbox from a trusted host app, so
interfaces like OpenURI, Screenshot, Background or DynamicLauncher are blocked;
add them in `DbusProxy.portals()` if a game needs one. `bwrap-steam` can also
talk to Steam's launcher service (`$SRT_LAUNCHER_SERVICE_ALONGSIDE_STEAM`).
On the system bus, nothing but the bus itself is reachable.

## Namespaces
The game gets its own user, UTS and cgroup namespaces, and its own PID
namespace. Exceptions:
- the IPC namespace stays shared with the host, as X11's MIT-SHM needs it;
- `bwrap-steam` shares the host's PID namespace, as pressure-vessel does, so
  the Steam API can see the running Steam client. This only holds with
  `BWRAP_NETWORK=none` or `host`: in the other modes pasta always starts the
  game in a new PID namespace.
