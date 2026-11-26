"""Stub of ARPES viewer's reader registry: the assistant reads ANTARES files only and calls the reader
directly (data/folder.py), so registering does nothing."""


class Loader:
    name = ""
    description = ""
    patterns = ()
    priority = 0


LOADERS = []


def register(loader):
    LOADERS.append(loader)
    return loader
