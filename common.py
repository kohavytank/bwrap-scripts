import hashlib
import json
import logging
import os
import random
import re
import shlex
import shutil
import string
import subprocess
import sys
from glob import glob
from os import PathLike
from pathlib import Path
from subprocess import Popen
from typing import Never, override

HOME = Path.home()
XDG_CACHE_HOME = Path(os.getenv("XDG_CACHE_HOME", HOME / ".cache"))
XDG_CONFIG_HOME = Path(os.getenv("XDG_CONFIG_HOME", HOME / ".config"))
XDG_DATA_HOME = Path(os.getenv("XDG_DATA_HOME", HOME / ".local" / "share"))
XDG_RUNTIME_DIR = Path(
    os.getenv("XDG_RUNTIME_DIR", Path("/run/user") / str(os.getuid()))
)
# Sandbox-private replacements for host caches that host programs also read
SANDBOX_CACHE_HOME = XDG_CACHE_HOME / "bwrap-sandbox"

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


class CmdBuilder:
    _program: str | PathLike[str]
    _argv: list[str | PathLike[str]]

    def __init__(self, program: str | PathLike[str]) -> None:
        self._program = program
        self._argv = [Path(program).name]

    def __repr__(self) -> str:
        return shlex.join(map(str, self.cmd))

    def args(self, *args: str | PathLike[str]) -> None:
        self._argv += args

    def opt(self, key: str, *values: str | PathLike[str]) -> None:
        self.args(f"--{key}", *values)

    @property
    def cmd(self) -> list[str | PathLike[str]]:
        return [self._program, *self._argv[1:]]

    def exec(self) -> Never:
        logger.info("%s", self)
        cmd = [str(a) for a in self.cmd]
        os.execvp(cmd[0], [Path(cmd[0]).name, *cmd[1:]])


class DbusProxy(CmdBuilder):
    _read_fd: int
    _write_fd: int
    session_bus: Path
    system_bus: Path
    _session_args: list[str | PathLike[str]]
    _system_args: list[str | PathLike[str]]
    _popen: Popen | None = None

    def __init__(self) -> None:
        super().__init__("xdg-dbus-proxy")
        self._read_fd, self._write_fd = os.pipe()
        DBUS_PROXY_DIR = XDG_RUNTIME_DIR / ".dbus-proxy"
        os.makedirs(DBUS_PROXY_DIR, exist_ok=True)
        random_name = "".join(random.sample(string.hexdigits, 5))
        self.session_bus = DBUS_PROXY_DIR / f"{random_name}.session.bus"
        self.system_bus = DBUS_PROXY_DIR / f"{random_name}.system.bus"
        self._session_args = []
        self._system_args = []
        # Base options
        self.opt("fd", str(self._write_fd))
        self.session_args(
            os.getenv(
                "DBUS_SESSION_BUS_ADDRESS",
                f"unix:path={XDG_RUNTIME_DIR / 'bus'}",
            ),
            self.session_bus,
        )
        self.session_opt("log")
        self.session_opt("filter")
        self.portals()
        self.system_args(
            "unix:path=/run/dbus/system_bus_socket",
            self.system_bus,
        )
        self.system_opt("log")
        self.system_opt("filter")

    @staticmethod
    def _opt(key: str, value: str | PathLike[str] | None = None) -> str:
        return f"--{key}" + (f"={value}" if value is not None else "")

    @override
    def opt(self, key: str, *values: str | PathLike[str]) -> None:
        assert len(values) <= 1
        self.args(self._opt(key, values[0] if len(values) > 0 else None))

    def session_args(self, *args: str | PathLike[str]) -> None:
        self._session_args += args

    def session_opt(self, key: str, value: str | PathLike[str] | None = None) -> None:
        self.session_args(self._opt(key, value))

    def session_see(self, name: str | None) -> None:
        if name:
            self.session_opt("see", name)

    def session_talk(self, name: str | None) -> None:
        if name:
            self.session_opt("talk", name)

    def session_own(self, name: str | None) -> None:
        if name:
            self.session_opt("own", name)

    def session_call(self, name: str, rule: str) -> None:
        self.session_opt("call", f"{name}={rule}")

    def session_broadcast(self, name: str, rule: str) -> None:
        self.session_opt("broadcast", f"{name}={rule}")

    def portals(self) -> None:
        """
        Allow only harmless XDG Desktop Portal interfaces. The portal treats
        this sandbox as a trusted host app (it is not a Flatpak), so
        interfaces such as Background, DynamicLauncher, OpenURI, Screenshot,
        Camera or Location could act outside the sandbox without a prompt.
        """
        PORTAL = "org.freedesktop.portal.Desktop"
        PATH = "/org/freedesktop/portal/desktop"
        self.session_see(PORTAL)
        for method in (
            "org.freedesktop.DBus.Properties.Get",
            "org.freedesktop.DBus.Properties.GetAll",
            "org.freedesktop.portal.Settings.*",
            "org.freedesktop.portal.Inhibit.*",
            "org.freedesktop.portal.GameMode.*",
            "org.freedesktop.portal.Realtime.*",
            "org.freedesktop.portal.NetworkMonitor.*",
            "org.freedesktop.portal.PowerProfileMonitor.*",
            "org.freedesktop.portal.MemoryMonitor.*",
            "org.freedesktop.portal.ProxyResolver.*",
        ):
            self.session_call(PORTAL, f"{method}@{PATH}")
        # Request and session objects created by those calls
        self.session_call(PORTAL, f"org.freedesktop.portal.Request.Close@{PATH}/*")
        self.session_call(PORTAL, f"org.freedesktop.portal.Session.Close@{PATH}/*")
        # Signals: setting/monitor changes and request responses
        self.session_broadcast(PORTAL, f"*@{PATH}")
        self.session_broadcast(PORTAL, f"*@{PATH}/*")

    def system_args(self, *args: str | PathLike[str]) -> None:
        self._system_args += args

    def system_opt(self, key: str, value: str | PathLike[str] | None = None) -> None:
        self.system_args(self._opt(key, value))

    def system_see(self, name: str | None) -> None:
        if name:
            self.system_opt("see", name)

    def system_talk(self, name: str | None) -> None:
        if name:
            self.system_opt("talk", name)

    def system_own(self, name: str | None) -> None:
        if name:
            self.system_opt("own", name)

    @override
    @property
    def cmd(self) -> list[str | PathLike[str]]:
        return super().cmd + self._session_args + self._system_args

    @property
    def read_fd(self) -> int:
        os.set_inheritable(self._read_fd, True)
        return self._read_fd

    def spawn(self) -> Popen:
        assert self._popen is None, "xdg-dbus-proxy has already been spawned"
        logger.info("%s", self)
        self._popen = Popen(
            self.cmd, pass_fds=[self._write_fd], stdout=sys.stdout, stderr=sys.stderr
        )
        # Wait until ready
        os.read(self._read_fd, 1)
        return self._popen


# Network namespace layout used with pasta. 198.18.0.0/15 is reserved for
# benchmarking, so it never collides with a real LAN.
_NET_ADDR = "198.18.0.2"
_NET_GW = "198.18.0.1"
_NET_DNS = "198.18.0.3"
# Private, link-local, CGNAT (Tailscale) and multicast ranges
_LAN_RANGES = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "224.0.0.0/4",
)


def _host_addresses() -> list[str]:
    """Addresses of the host's own interfaces, except loopback"""
    out = subprocess.run(
        ["ip", "-j", "addr", "show"], check=True, capture_output=True, text=True
    ).stdout
    return [
        a["local"]
        for iface in json.loads(out)
        for a in iface.get("addr_info", [])
        if a.get("local") and a.get("scope") != "host"
    ]


def _sandbox_mac() -> str | None:
    """
    A MAC address for the sandbox's network interface that stays the same
    across launches: otherwise the kernel picks a random one each time, and
    launchers that tie a saved login to the network adapters forget it.
    Derived from the machine ID, so the host's real MAC isn't exposed.
    """
    try:
        machine_id = Path("/etc/machine-id").read_text().strip()
    except OSError:
        return None
    if not machine_id:
        return None
    mac = bytearray(hashlib.sha256(f"bwrap-scripts:{machine_id}".encode()).digest()[:6])
    # Locally administered, unicast
    mac[0] = (mac[0] | 0x02) & ~0x01
    return ":".join(f"{b:02x}" for b in mac)


def _udev_props(dev: str) -> set[str]:
    try:
        rdev = os.stat(dev).st_rdev
        data = Path(f"/run/udev/data/c{os.major(rdev)}:{os.minor(rdev)}")
        return set(data.read_text().splitlines())
    except OSError:
        return set()


def _is_joystick(dev: str) -> bool:
    """
    Whether udev knows an input device as a joystick and not a keyboard:
    some keyboards and mice are also tagged as joysticks (which gives them
    uaccess ACLs), and they would leak keystrokes
    """
    props = _udev_props(dev)
    return "E:ID_INPUT_JOYSTICK=1" in props and "E:ID_INPUT_KEYBOARD=1" not in props


def _gamescope_ancestor() -> int | None:
    """PID of the closest gamescope process this one runs under"""
    pid = os.getppid()
    while pid > 1:
        try:
            exe = os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
            if Path(exe).name == "gamescope":
                return pid
        except OSError:
            pass  # e.g. a process of another user
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        # The command name may contain spaces or parentheses
        pid = int(stat.rsplit(")", 1)[1].split()[1])
    return None


def _listening_unix_inodes(path: str) -> set[str]:
    """Inodes of the Unix sockets listening on a filesystem path"""
    inodes = set()
    with open("/proc/net/unix") as f:
        next(f)
        for line in f:
            # Num RefCount Protocol Flags Type St Inode [Path]
            fields = line.split()
            if len(fields) >= 8 and fields[7] == path and int(fields[3], 16) & 0x10000:
                inodes.add(fields[6])
    return inodes


def _socket_inodes(pid: int) -> set[str]:
    """Inodes of the sockets a process holds open"""
    inodes = set()
    fd_dir = f"/proc/{pid}/fd"
    for fd in os.listdir(fd_dir):
        try:
            target = os.readlink(f"{fd_dir}/{fd}")
        except OSError:
            continue
        if target.startswith("socket:["):
            inodes.add(target[len("socket:[") : -1])
    return inodes


def _holds_listening_socket(pid: int, path: str | PathLike[str]) -> bool:
    """Whether a process holds the socket listening on a filesystem path"""
    try:
        return bool(_listening_unix_inodes(str(path)) & _socket_inodes(pid))
    except OSError:
        return False


def _socketpair_peers() -> dict[str, str]:
    """
    Inode of each unnamed connected Unix socket (e.g. from socketpair()) to
    the inode of its peer. Connections accepted on a listening socket are
    left out, as they carry its name.
    """
    try:
        out = subprocess.run(
            ["ss", "-xaH"], check=True, capture_output=True, text=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    # Netid State Recv-Q Send-Q Local-Address Inode Peer-Address Peer-Inode
    return {
        f[-3]: f[-1]
        for f in map(str.split, out.splitlines())
        if len(f) >= 8 and f[-4] == "*"
    }


def _xwayland_of(gamescope: int, listening: set[str]) -> bool:
    """
    Whether an Xwayland spawned by this gamescope holds a listening socket.
    It is reparented to init, so it is recognised by the socket pairs that
    gamescope created to talk to it, not by gamescope connecting to it as an
    X client (as with a host Xwayland).
    """
    gamescope_sockets = _socket_inodes(gamescope)
    peers = None
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if not Path(os.readlink(f"/proc/{pid}/exe")).name.startswith("Xwayland"):
                continue
            sockets = _socket_inodes(int(pid))
        except OSError:
            continue
        if listening & sockets:
            peers = peers if peers is not None else _socketpair_peers()
            if any(peers.get(s) in gamescope_sockets for s in sockets):
                return True
    return False


def _gamescope_x_server(display: str) -> int | None:
    """PID of the gamescope this runs under, if X display :display is its own"""
    pid = _gamescope_ancestor()
    if pid is None:
        return None
    try:
        listening = _listening_unix_inodes(f"/tmp/.X11-unix/X{display}")
        # gamescope itself holds the listening socket it hands to Xwayland.
        # Should a version leave it to Xwayland alone (which is reparented to
        # init), accept the Xwayland connected to this gamescope.
        if listening and (listening & _socket_inodes(pid) or _xwayland_of(pid, listening)):
            return pid
    except OSError:
        pass
    return None


SYSTEM_BWRAP = Path("/usr/bin/bwrap")


def _outer_bwrap() -> Path:
    """
    The bwrap that starts the sandbox: a private copy of the system one.

    Ubuntu's bwrap-userns-restrict AppArmor profile (loaded since Mint 27)
    attaches to /usr/bin/bwrap and denies every capability to what it runs,
    so pressure-vessel couldn't nest its own bwrap in a sandbox started from
    it. Started from the copy, the sandbox is unconfined, like any other
    program of the user, while pressure-vessel's own sandbox, which runs the
    game, goes through /usr/bin/bwrap (PRESSURE_VESSEL_BWRAP) and stays
    confined by that profile.

    The copy follows the system one, security updates included. Where
    unprivileged user namespaces are restricted, it couldn't create the
    sandbox at all, so the system bwrap is used instead.
    """
    try:
        restricted = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text()
    except OSError:
        restricted = "0"
    if restricted.strip() != "0" or not SYSTEM_BWRAP.exists():
        return SYSTEM_BWRAP
    copy = SANDBOX_CACHE_HOME / "bin" / "bwrap"
    system = SYSTEM_BWRAP.read_bytes()
    try:
        if copy.read_bytes() == system:
            return copy
    except OSError:
        pass
    copy.parent.mkdir(parents=True, exist_ok=True)
    tmp = copy.with_name(f".bwrap.{os.getpid()}")
    tmp.write_bytes(system)
    tmp.chmod(0o755)
    os.replace(tmp, copy)
    return copy


class Bwrap(CmdBuilder):
    dbus_proxy: DbusProxy
    # pasta's command, less the PID to attach to, and the routes to block in
    # its network. Empty when pasta isn't used
    _pasta: list[str]
    _blocked_routes: list[str]

    def __init__(self, dbus_proxy: DbusProxy, unshare_pid: bool = True) -> None:
        super().__init__(_outer_bwrap())
        self.dbus_proxy = dbus_proxy
        self._pasta = []
        self._blocked_routes = []
        # Base options
        self.opt("die-with-parent")
        self.opt("new-session")
        self.opt("clearenv")
        # Namespaces. IPC is left shared because X11 MIT-SHM needs it.
        # User namespaces stay enabled because pressure-vessel (used by UMU)
        # runs its own bwrap inside this sandbox.
        self.opt("unshare-user")
        self.opt("uid", str(os.getuid()))
        self.opt("gid", str(os.getgid()))
        if unshare_pid:
            self.opt("unshare-pid")
        self.opt("unshare-uts")
        self.opt("unshare-cgroup-try")
        # Base filesystem
        self.opt("proc", "/proc")
        self.opt("tmpfs", "/tmp")
        self.opt("dev", "/dev")
        self.ro("/usr", required=True)
        self.ro("/bin", required=True)
        self.ro("/lib", required=True)
        self.ro("/lib64", required=True)
        self.ro("/sbin")
        self.dir(XDG_RUNTIME_DIR, mode=0o0700)
        # Basic environment
        self.env("PATH", "/usr/bin:/usr/sbin")
        self.env("HOME")
        self.env("XDG_CACHE_HOME")
        self.env("XDG_CONFIG_HOME")
        self.env("XDG_DATA_HOME")
        self.env("XDG_RUNTIME_DIR", XDG_RUNTIME_DIR)
        # pressure-vessel would otherwise use its bundled bwrap, which no
        # AppArmor profile confines (see _outer_bwrap)
        if SYSTEM_BWRAP.exists():
            self.env("PRESSURE_VESSEL_BWRAP", SYSTEM_BWRAP)
        # D-Bus
        # REF: https://wiki.archlinux.org/title/Bubblewrap/Examples#Steam
        self.opt("sync-fd", str(self.dbus_proxy.read_fd))
        DBUS_SESSION_BUS = XDG_RUNTIME_DIR / "bus"
        self.rw(self.dbus_proxy.session_bus, DBUS_SESSION_BUS, required=True)
        self.env("DBUS_SESSION_BUS_ADDRESS", f"unix:path={DBUS_SESSION_BUS}")
        self.rw(
            self.dbus_proxy.system_bus,
            "/run/dbus/system_bus_socket",
            required=True,
        )

    def _perms(self, mode: int) -> None:
        self.opt("perms", f"{mode:04o}")

    def dir(self, dest: str | PathLike[str] | None, mode: int | None = None) -> None:
        if dest:
            if mode is not None:
                self._perms(mode)
            self.opt("dir", dest)

    def _bind(
        self,
        opt: str,
        src: str | PathLike[str] | None,
        dest: str | PathLike[str] | None = None,
        create_dir: bool = False,
        required: bool = False,
    ) -> None:
        if dest is None:
            dest = src
        if src and dest:
            if create_dir:
                os.makedirs(src, exist_ok=True)
                required = True
            self.opt(opt if required else f"{opt}-try", src, dest)

    def dev(
        self,
        src: str | PathLike[str] | None,
        dest: str | PathLike[str] | None = None,
        required: bool = False,
    ) -> None:
        self._bind("dev-bind", src, dest, required=required)

    def rw(
        self,
        src: str | PathLike[str] | None,
        dest: str | PathLike[str] | None = None,
        create_dir: bool = False,
        required: bool = False,
    ) -> None:
        self._bind("bind", src, dest, create_dir, required)

    def ro(
        self,
        src: str | PathLike[str] | None,
        dest: str | PathLike[str] | None = None,
        create_dir: bool = False,
        required: bool = False,
    ) -> None:
        self._bind("ro-bind", src, dest, create_dir, required)

    def ro_data(self, name: str, data: str, dest: str | PathLike[str]) -> None:
        # A real file rather than --ro-bind-data: pressure-vessel re-binds it
        # in its nested container, which fails for bwrap's unlinked temp file
        DATA_DIR = XDG_RUNTIME_DIR / ".bwrap-sandbox"
        os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
        path = DATA_DIR / name
        if not path.exists() or path.read_text() != data:
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(data)
            tmp.replace(path)
        self.ro(path, dest, required=True)

    def private_cache(self, name: str) -> None:
        """Give the sandbox its own copy of a cache dir shared with host apps"""
        self.rw(SANDBOX_CACHE_HOME / name, XDG_CACHE_HOME / name, create_dir=True)

    def env(self, key: str, value: str | PathLike[str] | None = None) -> None:
        if value is None:
            value = os.getenv(key)
        if value:
            self.opt("setenv", key, value)

    def network(self) -> None:
        """
        BWRAP_NETWORK selects the network access:
          internet (default): internet only; the host and the LAN blocked
          lan: internet and LAN; the host blocked
          none: no network at all
          host: share the host network (insecure, exposes host X11/services)
        The host is blocked through its loopback and its interface addresses
        at launch; a router forwarding its public address back to the host
        (hairpin NAT) can still reach host services exposed that way.
        """
        mode = os.getenv("BWRAP_NETWORK", "internet")
        if mode == "host":
            logger.warning(
                "BWRAP_NETWORK=host: the sandbox can reach host services, "
                "the LAN and abstract sockets like the host X server"
            )
            self.ro("/etc/resolv.conf")
            return
        if mode == "none":
            self.opt("unshare-net")
            return
        if mode not in ("internet", "lan"):
            sys.exit(f"Unknown BWRAP_NETWORK={mode!r}")
        for tool, package in (("pasta", "passt"), ("ip", "iproute2")):
            if shutil.which(tool) is None:
                sys.exit(
                    f"{tool} (from {package}) is required for network access; "
                    "install it or set BWRAP_NETWORK=none"
                )
        self._pasta = [
            "pasta",
            "--config-net",
            "--quiet",
            "--no-map-gw",
            # No port forwarding in either direction
            *("-t", "none", "-u", "none", "-T", "none", "-U", "none"),
            *("-a", _NET_ADDR, "-n", "24", "-g", _NET_GW),
            *("--dns-forward", _NET_DNS),
        ]
        mac = _sandbox_mac()
        if mac is None:
            logger.warning(
                "Can't read /etc/machine-id: the sandbox's MAC address changes "
                "at each launch, which may log games out"
            )
        else:
            self._pasta += ["--ns-mac-addr", mac]
        # The host's own addresses: pasta would otherwise reach services
        # listening on them (e.g. 0.0.0.0) through its host-side sockets
        routes = _host_addresses()
        if mode == "internet":
            # IPv6 LAN addresses are global, so they can't be blackholed
            self._pasta.append("-4")
            routes = [*_LAN_RANGES, *(r for r in routes if ":" not in r)]
        self._blocked_routes = list(dict.fromkeys(routes))
        # Even for bwrap-steam: a game with network access can't see or signal
        # the host's processes
        self.opt("unshare-pid")
        self.ro_data("resolv.conf", f"nameserver {_NET_DNS}\n", "/etc/resolv.conf")

    def display(self) -> None:
        """
        BWRAP_X11 selects the X server the sandbox can use:
          gamescope (default): only the X server of the gamescope this runs
            nested in (`gamescope -- bwrap-… <command>`); refuses to start
            otherwise
          none: no X11 at all (e.g. a Wayland-only game)
          host: the host X server (insecure: the app can log keys, read the
            screen and type into other windows)
        """
        mode = os.getenv("BWRAP_X11", "gamescope")
        if mode not in ("gamescope", "none", "host"):
            sys.exit(f"Unknown BWRAP_X11={mode!r}")
        gamescope = os.getenv("GAMESCOPE_WAYLAND_DISPLAY")
        # X11: only the socket of $DISPLAY, never the whole directory
        DISPLAY = os.getenv("DISPLAY", "")
        m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", DISPLAY)
        if mode == "gamescope":
            # Checked through the process tree, not the environment, so a
            # stray GAMESCOPE_* variable can't hand out the host X server
            pid = None if m is None else _gamescope_x_server(m[1])
            if pid is None:
                sys.exit(
                    "BWRAP_X11=gamescope: not running nested in gamescope. "
                    "Start it as `gamescope -- <command>` (Steam launch options: "
                    "`gamescope -- bwrap-steam %command%`), or set BWRAP_X11=none "
                    "(no X11) or BWRAP_X11=host (insecure, exposes the host X server)."
                )
            self.rw(f"/tmp/.X11-unix/X{m[1]}")
            self.env("DISPLAY")
            self._gamescope_wsi(pid)
        elif mode == "host" and DISPLAY:
            if m is None:
                logger.warning("Unsupported DISPLAY=%r, X11 not exposed", DISPLAY)
            else:
                logger.warning(
                    "BWRAP_X11=host: exposing the host X server, the sandboxed "
                    "app can log keys, read the screen and type into other "
                    "windows. Run it nested in gamescope to prevent this."
                )
                self.rw(f"/tmp/.X11-unix/X{m[1]}")
                self.env("DISPLAY")
                _XAUTHORITY = "XAUTHORITY"
                self.ro(os.getenv(_XAUTHORITY, HOME / ".Xauthority"))
                self.env(_XAUTHORITY)
        # Wayland: under gamescope, only gamescope's own compositor
        WAYLAND_DISPLAY = os.getenv("WAYLAND_DISPLAY")
        if WAYLAND_DISPLAY and gamescope in (None, WAYLAND_DISPLAY):
            self.rw(XDG_RUNTIME_DIR / WAYLAND_DISPLAY)
            self.env("WAYLAND_DISPLAY")

    def _gamescope_wsi(self, pid: int) -> None:
        """
        gamescope's WSI Vulkan layer, so Vulkan games present straight to
        gamescope instead of through its Xwayland. Taken from the running
        gamescope's own install, as the layer must match its version. Without
        it games still work, through Xwayland.
        """
        GAMESCOPE_WAYLAND_DISPLAY = os.getenv("GAMESCOPE_WAYLAND_DISPLAY", "")
        socket = XDG_RUNTIME_DIR / GAMESCOPE_WAYLAND_DISPLAY
        if (
            "/" in GAMESCOPE_WAYLAND_DISPLAY
            or not GAMESCOPE_WAYLAND_DISPLAY
            or not _holds_listening_socket(pid, socket)
        ):
            logger.warning("gamescope's Wayland socket not found, no gamescope WSI layer")
            return
        try:
            exe = os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
        except OSError:
            return
        layers = glob(
            str(
                Path(exe).parent.parent
                / "share/vulkan/implicit_layer.d/VkLayer_FROG_gamescope_wsi*.json"
            )
        )
        if not layers:
            logger.warning("gamescope's WSI layer not found next to %s", exe)
            return
        for manifest in map(Path, layers):
            # A layer installed under /usr is already visible and searched
            if manifest.is_relative_to("/usr"):
                continue
            try:
                data = json.loads(manifest.read_text())
                library_path = data["layer"]["library_path"]
                library = Path(library_path)
            except (OSError, ValueError, KeyError, TypeError) as e:
                # Not fatal: games still work through Xwayland
                logger.warning("Skipping gamescope WSI layer %s: %r", manifest, e)
                continue
            # Visible only to the loader, not the whole host layer dir
            dest = XDG_DATA_HOME / "vulkan" / "implicit_layer.d" / manifest.name
            if "/" in library_path and not library.is_absolute():
                # Relative to the manifest, which is mounted elsewhere: mount
                # a copy pointing at the library's absolute path instead
                library = (manifest.parent / library).resolve()
                data["layer"]["library_path"] = str(library)
                self.ro_data(f"gamescope-{manifest.name}", json.dumps(data, indent=4), dest)
            else:
                # Absolute, or a bare name found through the library path
                self.ro(manifest, dest)
            # Its directory also holds the libraries of its RUNPATH
            if library.is_absolute() and not library.is_relative_to("/usr"):
                self.ro(library.parent)
        self.rw(socket)
        self.env("GAMESCOPE_WAYLAND_DISPLAY")
        self.env("ENABLE_GAMESCOPE_WSI")
        # Frame limiter override, read-only for the layer
        GAMESCOPE_LIMITER_FILE = os.getenv("GAMESCOPE_LIMITER_FILE")
        if GAMESCOPE_LIMITER_FILE and Path(GAMESCOPE_LIMITER_FILE).parent == XDG_RUNTIME_DIR:
            self.ro(GAMESCOPE_LIMITER_FILE)
            self.env("GAMESCOPE_LIMITER_FILE")

    def gpus(self) -> None:
        self.dev("/dev/dri")
        for d in glob("/dev/nvidia*"):
            self.dev(d)
        # Shader caches (kept apart from the host's, so poisoned entries
        # cannot reach host GL/Vulkan apps). The cache locations always point
        # to these private dirs, even if the host overrides them.
        self.private_cache("mesa_shader_cache")
        self.env("MESA_SHADER_CACHE_DIR", XDG_CACHE_HOME / "mesa_shader_cache")
        self.env("MESA_SHADER_CACHE_MAX_SIZE")
        self.env("MESA_SHADER_CACHE_DISABLE")
        self.private_cache("radv_builtin_shaders")
        self.private_cache("nvidia")
        self.env("__GL_SHADER_DISK_CACHE_PATH", XDG_CACHE_HOME / "nvidia" / "GLCache")
        self.env("__GL_SHADER_DISK_CACHE_SIZE")
        self.env("__GL_SHADER_DISK_CACHE")

    def audio(self) -> None:
        # ALSA
        self.dev("/dev/snd")
        # PulseAudio
        self.rw(XDG_RUNTIME_DIR / "pulse")
        # PipeWire: a socket of $XDG_RUNTIME_DIR, never a path elsewhere nor
        # a privileged *-manager socket
        _PIPEWIRE_REMOTE = "PIPEWIRE_REMOTE"
        PIPEWIRE_REMOTE = os.getenv(_PIPEWIRE_REMOTE, "pipewire-0")
        if (
            "/" in PIPEWIRE_REMOTE
            or PIPEWIRE_REMOTE in ("", ".", "..")
            or PIPEWIRE_REMOTE.endswith("-manager")
        ):
            logger.warning(
                "%s=%r is not an unprivileged socket name, using pipewire-0",
                _PIPEWIRE_REMOTE,
                PIPEWIRE_REMOTE,
            )
            PIPEWIRE_REMOTE = "pipewire-0"
        self.rw(XDG_RUNTIME_DIR / PIPEWIRE_REMOTE)
        self.env(_PIPEWIRE_REMOTE, PIPEWIRE_REMOTE)

    def input(self) -> None:
        events = glob("/dev/input/event*")
        # Fail closed: a readable device not known to be a joystick (e.g. a
        # keyboard, or anything when udev data is unavailable) is sensitive
        sensitive_readable = any(
            os.access(d, os.R_OK) and not _is_joystick(d) for d in events
        )
        if not sensitive_readable:
            # Only joysticks are accessible: bind the dir to keep hotplug
            self.dev("/dev/input")
            return
        # e.g. member of the "input" group: joysticks only
        logger.warning("Non-joystick input devices are readable; exposing joysticks only")
        for d in [*glob("/dev/input/js*"), *events]:
            if _is_joystick(d):
                self.dev(d)

    def _enter_network(self) -> None:
        """
        Move this process, which then becomes bwrap, to a network namespace
        that pasta connects to the internet.

        pasta could start bwrap itself, but it would also give it a new IPC
        namespace. The MIT-SHM segment IDs that the game sends to the X server
        would then designate unrelated segments of the host, if any: apps
        crash with a BadValue X error when such a segment is too small.
        """
        # Started before leaving the host's network, as pasta connects through
        # it, but waits for the namespaces to exist
        read_fd, write_fd = os.pipe()
        pasta = Popen(
            ["sh", "-c", 'read -r _ && exec "$@"', "sh", *self._pasta, str(os.getpid())],
            stdin=read_fd,
        )
        os.close(read_fd)
        uid, gid = os.getuid(), os.getgid()
        try:
            os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)
            # Root in this namespace, to set up its routes. bwrap then creates
            # another user namespace, without any capability on this one
            Path("/proc/self/setgroups").write_text("deny")
            Path("/proc/self/uid_map").write_text(f"0 {uid} 1")
            Path("/proc/self/gid_map").write_text(f"0 {gid} 1")
        except OSError as e:
            sys.exit(f"Can't create the sandbox's network namespace: {e}")
        os.write(write_fd, b"\n")
        os.close(write_fd)
        # pasta goes to the background once the network is ready, and exits
        # with this process
        if pasta.wait() != 0:
            sys.exit("pasta couldn't set up the sandbox's network")
        try:
            for route in self._blocked_routes:
                subprocess.run(["ip", "route", "replace", "blackhole", route], check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            sys.exit(f"Can't block the host and the LAN: {e}")
        try:
            # Allow unprivileged ping, like pasta does for commands it starts
            Path("/proc/sys/net/ipv4/ping_group_range").write_text("0 0")
        except OSError as e:
            logger.warning("ping won't work in the sandbox: %s", e)

    @override
    def exec(self) -> Never:
        self.dbus_proxy.spawn()
        if self._pasta:
            logger.info("%s", shlex.join(self._pasta))
            self._enter_network()
        super().exec()


def main(bwrap: Bwrap, command: list[str]) -> Never:
    bwrap.args(*command)
    bwrap.exec()
