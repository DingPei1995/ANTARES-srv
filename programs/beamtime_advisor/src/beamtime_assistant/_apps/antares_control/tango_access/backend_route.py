# -*- coding: utf-8 -*-
"""
A backend that sends a few named devices to other backends and everything else to the main one.

Used for the direct link to the analyser program (acquisition "direct" mode): the analyser is the
pseudo device of config/acquisition.json (modes.direct.analyser_device), served by
acquisition/mbs_tcp.MbsTcpBackend over TCP; every other device is Tango as before. The Gateway, its
read-only switch and its log see one backend, so nothing else has to know.

The second lock (writes_allowed, installed by the Gateway) is handed down to every routed backend.
"""


class RoutingBackend(object):
    def __init__(self, main, routes):
        self.main = main
        self.routes = {str(k).lower(): v for k, v in routes.items()}
        self._writes_allowed = None

    # the Gateway reads these from its backend
    @property
    def name(self):
        return self.main.name

    @property
    def host(self):
        return getattr(self.main, "host", "?")

    @property
    def host_source(self):
        return getattr(self.main, "host_source", "")

    @property
    def writes_allowed(self):
        return self._writes_allowed

    @writes_allowed.setter
    def writes_allowed(self, function):
        self._writes_allowed = function
        for backend in [self.main] + list(self.routes.values()):
            backend.writes_allowed = function

    def routed(self, device):
        """The backend that serves `device`."""
        return self.routes.get(str(device).lower(), self.main)

    def __getattr__(self, name):                 # find_devices, release_idle... of the main backend
        return getattr(self.main, name)

    def read_state(self, device):
        return self.routed(device).read_state(device)

    def read_attribute(self, device, attribute):
        return self.routed(device).read_attribute(device, attribute)

    def list_attributes(self, device):
        return self.routed(device).list_attributes(device)

    def list_commands(self, device):
        return self.routed(device).list_commands(device)

    def read_property(self, device, name):
        return self.routed(device).read_property(device, name)

    def command(self, device, name, argument=None):
        return self.routed(device).command(device, name, argument)

    def write_attribute(self, device, attribute, value):
        return self.routed(device).write_attribute(device, attribute, value)

    def release_idle(self, max_idle_s=60.0, keep=()):
        return self.main.release_idle(max_idle_s, keep)

    def open_connections(self):
        return self.main.open_connections() + sum(b.open_connections() for b in self.routes.values())
