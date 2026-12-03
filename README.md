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
gamescope's own X server, not the host's (see `BWRAP_X11` below).
gamescope's options go before `--`, e.g. fullscreen at 2560×1440, 144 FPS:
```sh
gamescope -W 2560 -H 1440 -r 144 -f -- bwrap-steam %command%
```

> [!IMPORTANT]
> Launch options set to just `bwrap-steam %command%` no longer start the game:
> the wrapper refuses to run outside gamescope. Add `gamescope -- ` in front,
> or, to keep exposing the host X server (insecure), use
> `BWRAP_X11=host bwrap-steam %command%`.

Run gamescope only once: a second gamescope nested inside it (e.g. also
enabled in a launcher) makes gamescope's WSI layer show a
"non-Gamescope swapchain" error dialog.

# `bwrap-umu`
`bwrap` wrapper for games launched with [UMU](https://github.com/Open-Wine-Components/umu-launcher)

```sh
bwrap-umu [additional bwrap options...] <command to execute...>
```

Environment variable | Description | Set by _Heroic_ | Set by _Faugus_
:-:|:--|:-:|:-:
`STEAM_COMPAT_INSTALL_PATH` | Path to the installation directory of the game | ✅ | ⚠️
`WINEPREFIX` | Path to the Wine prefix used by the game | ✅ | ✅
`PROTONPATH` | Path to the installation directory of Proton | ✅ | ✅

> [!WARNING]
> If you use _Faugus Launcher_
> and the installation directory of your game is outside the `WINEPREFIX`,
> then you need to manually set `STEAM_COMPAT_INSTALL_PATH`.

## Security notes

Variable | Description
:-:|:--
`BWRAP_NETWORK` | `internet` (default): internet only, the host and the LAN are blocked. `lan`: internet and LAN, the host is blocked. `none`: no network. `host`: share the host network (insecure). The host is blocked by its loopback and interface addresses; a router forwarding its public address back to the host (hairpin NAT) is not covered.
`BWRAP_X11` | `gamescope` (default): only the X server of the [gamescope](https://github.com/ValveSoftware/gamescope) the wrapper runs nested in; refuses to start otherwise. `none`: no X11 (e.g. a game using Wine's Wayland driver). `host`: the host X server (insecure, see below).

Requirements: [`pasta`](https://passt.top) (package `passt`) and `ip` (iproute2) for the `internet` and `lan` modes.

> [!CAUTION]
> **X11 is not isolated.** Any X11 client can log keys, read the screen and
> type into other windows (e.g. a terminal). That's why games run nested in
> gamescope by default (`gamescope -- bwrap-umu …`, or a launcher's gamescope
> option if it starts gamescope outside the wrapper): the game then only sees
> gamescope's own X server. The wrapper checks this through the process tree
> (its gamescope ancestor must own `$DISPLAY`'s socket), not the environment.
> `BWRAP_X11=host` gives up this protection and prints a warning.

In the `gamescope` mode, gamescope's WSI Vulkan layer is also exposed (taken
from the running gamescope's install, so it matches its version), with
gamescope's Wayland socket and frame limiter file: Vulkan games then present
straight to gamescope rather than through its Xwayland. Only the 64-bit layer
is used if gamescope was built without the 32-bit one.

Requirements: [`gamescope`](https://github.com/ValveSoftware/gamescope) for the `gamescope` mode.

Writable host paths that remain shared between all sandboxed games:
the UMU runtime (`~/.local/share/umu`, `~/.cache/umu`), the protonfixes and
winetricks caches. Don't run `umu-run` outside the sandbox, or a compromised
game could plant code there that runs unsandboxed.
Shader caches are kept separate from the host's, in `~/.cache/bwrap-sandbox`.

Only harmless XDG Desktop Portal interfaces are reachable over D-Bus
(Settings, Inhibit, GameMode, Realtime, network/power/memory monitors, proxy
resolver). The portal can't tell this sandbox from a trusted host app, so
interfaces like OpenURI, Screenshot, Background or DynamicLauncher are blocked;
add them in `DbusProxy.portals()` if a game needs one.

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

It acts on the most recently started gamescope; use `--display :N` to pick
another. Requires `xprop` (package `x11-utils`).
