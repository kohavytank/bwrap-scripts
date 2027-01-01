# Installation
```sh
./deploy
```
copies the scripts to `~/.local/opt/bwrap-scripts` and links `bwrap-steam`,
`bwrap-umu` and `gamescope-switch` into `~/.local/bin`, which must be in your
`PATH`. Run it again after each change. Point launchers at the links (e.g.
`~/.local/bin/bwrap-umu`) rather than at the copies or the repository: they
then keep working if the scripts move. `--prefix` and `--bin-dir` pick other
directories, `--dry-run` only shows what would be done.

Requirements:
- Python 3.12 or later
- [`bwrap`](https://github.com/containers/bubblewrap) (package `bubblewrap`)
  and [`xdg-dbus-proxy`](https://github.com/flatpak/xdg-dbus-proxy)
- `git`, for `deploy`
- [`pasta`](https://passt.top) (package `passt`) and `ip` (iproute2), for the
  `internet` and `lan` network modes
- [`gamescope`](https://github.com/ValveSoftware/gamescope), for the
  `gamescope` display mode, and `ss` (iproute2), which its check may use
- `xprop` (package `x11-utils` on Debian/Ubuntu, `xprop` on Fedora,
  `xorg-xprop` on Arch), for `gamescope-switch`

# `bwrap-steam`
`bwrap` wrapper for games launched with Steam

```sh
bwrap-steam [additional bwrap options...] <command to execute...>
```

## Usage
Set the _Launch Options_ of your game to:
```sh
gamescope -- bwrap-steam %command%
```
gamescope must come first, outside the sandbox: the game only sees
gamescope's own X server, not the host's (see [Display](#display)).
gamescope's options go before `--`, e.g. fullscreen at 2560×1440, 144 FPS:
```sh
gamescope -W 2560 -H 1440 -r 144 -f -- bwrap-steam %command%
```

> [!IMPORTANT]
> By default both wrappers refuse to start outside gamescope. To run a game
> without it, set `BWRAP_X11=none` (no X11, e.g. for Wine's Wayland driver)
> or `BWRAP_X11=host` (insecure, exposes the host X server), e.g.
> `BWRAP_X11=none bwrap-steam %command%`.

Run gamescope only once: a second gamescope nested inside it (e.g. also
enabled in a launcher) makes gamescope's WSI layer show a
"non-Gamescope swapchain" error dialog.

# `bwrap-umu`
`bwrap` wrapper for games launched with [UMU](https://github.com/Open-Wine-Components/umu-launcher)

```sh
bwrap-umu [additional bwrap options...] <command to execute...>
```

## Usage
Make the launcher run `umu-run` through gamescope and the wrapper, e.g.:
```sh
gamescope -- bwrap-umu umu-run <game executable>
```
Typically that means adding `gamescope -- bwrap-umu` as a wrapper command in
the launcher's settings for the game, or enabling the launcher's gamescope
option and adding just `bwrap-umu`, as long as the launcher starts gamescope
outside the wrapper. As with Steam, run gamescope only once.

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
`BWRAP_NETWORK` | `internet` (default): IPv4 internet only, the host and the LAN are blocked. `lan`: internet (IPv4 and IPv6) and LAN, the host is blocked. `none`: no network. `host`: share the host network (insecure, also gives up the X11 isolation, see [Display](#display)).
`BWRAP_X11` | `gamescope` (default): only the X server of the gamescope the wrapper runs nested in; refuses to start otherwise. `none`: no X11. `host`: the host X server (insecure, see [Display](#display)).

## Network
In the `internet` and `lan` modes the game runs in its own network namespace
behind `pasta`, with no port forwarded in either direction. The host is
blocked by its loopback and its interface addresses at launch; a router
forwarding its public address back to the host (hairpin NAT) is not covered.
The `internet` mode disables IPv6, as IPv6 LAN addresses are global and can't
be told apart from the internet.

The sandbox's network interface gets a MAC address derived from
`/etc/machine-id`: it stays the same across launches, as some launchers tie
a saved login to the network adapters and would otherwise forget it each
time, and it doesn't reveal the host's real MAC address.

## Display
> [!CAUTION]
> **`BWRAP_X11=host` and `BWRAP_NETWORK=host` give up the X11 isolation.**
> X11 doesn't isolate its clients from each other: any of them can log keys,
> read the screen and type into other windows (e.g. a terminal). By default
> the game is run nested in gamescope (`gamescope -- bwrap-umu …`, or a
> launcher's gamescope option if it starts gamescope outside the wrapper) and
> only sees gamescope's own X server, so it can only reach the windows shown
> inside that gamescope. The wrapper checks this through the process tree (its
> gamescope ancestor must own `$DISPLAY`'s socket), not the environment.
> - `BWRAP_X11=host` exposes the host X server instead, with all its windows.
> - `BWRAP_NETWORK=host` shares the host's network namespace, where the host
>   X server also listens on an abstract socket: the game can connect to it
>   whatever `BWRAP_X11` says.
>
> Both print a warning.

Only the socket of `$DISPLAY` is bound, never the whole `/tmp/.X11-unix`.
Wayland: only the socket of `$WAYLAND_DISPLAY`; under gamescope, only
gamescope's own, so outside gamescope (`BWRAP_X11=none` or `host`) the game
can use the host's Wayland compositor.

In the `gamescope` mode, gamescope's WSI Vulkan layer is also exposed (taken
from the running gamescope's install, so it matches its version), with
gamescope's Wayland socket and frame limiter file: Vulkan games then present
straight to gamescope rather than through its Xwayland. Only the 64-bit layer
is used if gamescope was built without the 32-bit one.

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
- the IPC namespace stays shared with the host, as X11's MIT-SHM needs it: the
  game can reach the System V shared memory of the user's other apps;
- `bwrap-steam` shares the host's PID namespace, as pressure-vessel does, so
  the Steam API can see the running Steam client. This only holds with
  `BWRAP_NETWORK=none` or `host`: in the other modes the game always gets its
  own PID namespace.

In the `internet` and `lan` modes the wrapper creates the network namespace
itself and has pasta attach to it, rather than letting pasta start the game:
pasta would also create an IPC namespace, where the MIT-SHM segment IDs sent to
the X server designate unrelated segments of the host. Apps then crash with
`BadValue … X_ShmPutImage` whenever such a segment is too small.

## AppArmor (Ubuntu 26.04, Linux Mint 27)
- Ubuntu's `bwrap-userns-restrict` profile confines `/usr/bin/bwrap` and denies
  every capability to what it runs, so pressure-vessel couldn't nest its own
  bwrap in the sandbox. The sandbox is therefore started from a private copy,
  `~/.cache/bwrap-sandbox/bin/bwrap`, replaced whenever it differs from
  `/usr/bin/bwrap` (security updates included). The copy is unconfined, like
  any other program of the user. pressure-vessel is pointed at `/usr/bin/bwrap`
  (`PRESSURE_VESSEL_BWRAP`), so the game it runs stays under that profile.
  Where `kernel.apparmor_restrict_unprivileged_userns` is on, the copy
  couldn't create the sandbox, and `/usr/bin/bwrap` is used directly.

# `gamescope-switch`
Switch between the windows shown inside a gamescope window (e.g. a game and
its launcher or a dialog hidden behind it): gamescope shows one window at a
time and has no Alt+Tab of its own.

Start gamescope in the mode that lets the window be chosen, with the game
run through `gamescope-switch run`. In that mode gamescope shows nothing until
a window is chosen, so `run` keeps one chosen: each new window is shown as it
opens, like gamescope does by default, and another one when the shown window
closes. In Steam's _Launch Options_:
```sh
gamescope --virtual-connector-strategy SteamControlled -- gamescope-switch run bwrap-steam %command%
```

Then, from the desktop, e.g. bound to a keyboard shortcut (Cinnamon:
_Keyboard_ → _Shortcuts_ → _Custom Shortcuts_):

Command | Effect
:--|:--
`gamescope-switch` or `gamescope-switch next` | Show the next window
`gamescope-switch prev` | Show the previous window
`gamescope-switch list` | List the windows, `*` marking the shown one
`gamescope-switch select <id or name>` | Show the window with that ID, or whose name contains that text
`gamescope-switch close` | Ask the shown window to close, like Alt+F4 (the program may ask to confirm, or ignore it)

It acts on the gamescope of `$DISPLAY` if there is one (i.e. when run inside
gamescope), else on the most recently started gamescope; use `--display :N`
to pick another. Requires `xprop`, and `libX11` (which `xprop` uses) for `close`.
