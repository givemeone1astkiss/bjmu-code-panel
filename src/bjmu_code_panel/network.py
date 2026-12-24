"""Use local Windows network state to interrupt reconnect delays."""

import ctypes as ct
import os
import struct

# MIB_IPFORWARDTABLE has a DWORD count followed by MIB_IPFORWARDROW entries.
_ROW = struct.Struct("<14I")
_INSUFFICIENT_BUFFER = 122


def _connected():
    """Read the OS connectivity flag without contacting any remote host."""
    if os.name != "nt":
        return None
    try:
        check = ct.windll.wininet.InternetGetConnectedState
        check.argtypes = (ct.POINTER(ct.c_uint32), ct.c_uint32)
        check.restype = ct.c_int
        flags = ct.c_uint32()
        return bool(check(ct.byref(flags), 0))
    except (AttributeError, OSError):
        return None


def _routes():
    if os.name != "nt":
        return None
    read = ct.windll.iphlpapi.GetIpForwardTable
    read.argtypes = (ct.c_void_p, ct.POINTER(ct.c_uint32), ct.c_int)
    read.restype = ct.c_uint32
    size = ct.c_uint32()
    if read(None, ct.byref(size), False) != _INSUFFICIENT_BUFFER:
        return None
    buf = ct.create_string_buffer(size.value)
    # A table growing between calls can be retried on the next manager tick.
    if read(buf, ct.byref(size), False):
        return None
    (count,) = struct.unpack_from("<I", buf)
    if count > (len(buf) - 4) // _ROW.size:
        return None
    routes = set()
    for i in range(count):
        dest, mask, _, gateway, interface, kind, _, _, _, metric, *_ = _ROW.unpack_from(
            buf, 4 + i * _ROW.size
        )
        # Addresses are in network byte order. Ignore loopback, multicast,
        # broadcast and invalid routes, plus volatile fields such as route age.
        if kind in (3, 4) and dest & 255 != 127 and dest & 255 < 224:
            routes.add((dest, mask, gateway, interface, metric))
    return routes


class RouteMonitor:
    def __init__(self):
        self.previous = None
        self.connected = None

    def changed(self):
        """Signal new paths or VPN removal with a fallback default route."""
        connected = _connected()
        restored = connected is True and self.connected is False
        if connected is not None:
            self.connected = connected
        try:
            current = _routes()
        except (AttributeError, OSError, struct.error):
            return restored
        if current is None:
            return restored
        previous, self.previous = self.previous, current
        if previous is None or previous == current:
            return restored
        return bool(current - previous) or any(mask == 0 for _, mask, *_ in current)
