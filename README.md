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

Requirements: [`pasta`](https://passt.top) (package `passt`) and `ip` (iproute2) for the `internet` and `lan` modes.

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
