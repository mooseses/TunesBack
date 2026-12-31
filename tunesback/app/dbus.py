"""Asking other programs for something over D-Bus, on Linux."""
from __future__ import annotations


class NoSuchService(OSError):
    """The program that would answer isn't installed."""


class UInt(int):
    """A number that the other program wants unsigned."""


class File(int):
    """An open file (its descriptor) to hand to the other program. It gets one of its own: close yours."""


_TYPES = ((UInt, "u"), (File, "h"), (int, "i"), (str, "s"), (list, "as"), (dict, "a{sv}"))


def call(service: str, path: str, interface: str, method: str, *args, system: bool = False, seconds: float = 60) -> list:
    """Call another program and return its answer. `system`: one that runs for the whole computer."""
    try:
        from jeepney import DBusAddress, DBusErrorResponse, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        from jeepney.wrappers import unwrap_msg
    except ImportError as e:
        raise NoSuchService(str(e)) from e
    signature = "".join(next(code for kind, code in _TYPES if isinstance(arg, kind)) for arg in args)
    try:
        with open_dbus_connection("SYSTEM" if system else "SESSION", enable_fds=True) as bus:
            message = new_method_call(DBusAddress(path, bus_name=service, interface=interface), method, signature or None, args)
            return list(unwrap_msg(bus.send_and_get_reply(message, timeout=seconds)))
    except DBusErrorResponse as e:
        missing = ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner")
        raise (NoSuchService if e.name in missing else OSError)(f"{e.name}: {' '.join(map(str, e.data))}") from e
    except OSError:
        raise
    except Exception as e:  # no message bus here, or one that doesn't let TunesBack in
        raise OSError(f"There's no answer over D-Bus: {e!r}") from e
