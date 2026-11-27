# -*- coding: utf-8 -*-
"""
Turns a Tango error (DevFailed) or any other exception into something short
that can be shown, logged and counted. No import of tango here: DevFailed is
recognised by its shape (args = list of DevError with .reason and .desc).

Categories (used by the read-only test and by logs/tango_read_errors.log):

    DATABASE_UNREACHABLE   the Tango database (TANGO_HOST) does not answer
    NOT_IN_DATABASE        the device name is not defined in the database
    NOT_EXPORTED           defined, but its device server is not running
    SERVER_UNREACHABLE     server running, but this PC cannot reach its host/port
    TIMEOUT                the device did not answer in time
    ATTRIBUTE_NOT_FOUND    the device has no attribute with this name
    COMMAND_NOT_FOUND      the device has no command with this name
    READ_FAILED            the device answered with an error for this attribute
    INVALID_QUALITY        the attribute was read but its quality is INVALID (no value)
    NOT_WRITABLE           the interface wants to write an attribute that is read-only
    BAD_VALUE              a value could not be converted to the type Tango expects
    OTHER                  anything else
"""

_RULES = (
    ("DATABASE_UNREACHABLE", ("api_cantconnecttodatabase", "api_databaseaccess", "tango_host",
                              "cannot connect to the database", "can't build connection to tango database")),
    ("NOT_IN_DATABASE", ("db_devicenotdefined", "api_devicenotdefined", "not defined in the database")),
    ("NOT_EXPORTED", ("api_devicenotexported", "not exported")),
    ("TIMEOUT", ("api_devicetimedout", "timeout", "timed out")),
    ("SERVER_UNREACHABLE", ("api_cantconnecttodevice", "api_corbaexception", "api_serverntrunning",
                            "transient", "comm_failure", "object_not_exist", "failed to connect",
                            "connection refused")),
    ("ATTRIBUTE_NOT_FOUND", ("api_attrnotfound", "attribute not found", "api_attributenotfound")),
    ("COMMAND_NOT_FOUND", ("api_commandnotfound", "command not found")),
    ("NOT_WRITABLE", ("api_attrnotwritable", "not writable")),
    ("BAD_VALUE", ("api_incompatibleattrdatatype", "api_incompatiblecmdargumenttype", "api_wattroutsidelimit")),
)

CONNECTION_CATEGORIES = ("DATABASE_UNREACHABLE", "NOT_IN_DATABASE", "NOT_EXPORTED",
                         "SERVER_UNREACHABLE", "TIMEOUT")

HINTS = {
    "DATABASE_UNREACHABLE": "Check TANGO_HOST (on the operation PC: echo %TANGO_HOST%), the network and the firewall.",
    "NOT_IN_DATABASE": "The name in data/interface.json or config/acquisition.json is wrong or the device was "
                       "renamed/removed. Look for it in Jive.",
    "NOT_EXPORTED": "The device server is stopped. Check it in Astor. Not a problem of this program.",
    "SERVER_UNREACHABLE": "The database knows the device but its server host/port cannot be reached from this PC "
                          "(host name resolution, firewall, server crashed).",
    "TIMEOUT": "The device is slow or blocked. Try a larger timeout_ms in config/settings.json.",
    "ATTRIBUTE_NOT_FOUND": "The attribute name taken from the COOX screen does not exist on the device. Compare "
                           "with the 'attributes of the device' line in the report (case, spelling).",
    "COMMAND_NOT_FOUND": "The command name taken from the COOX screen does not exist on the device.",
    "READ_FAILED": "The device itself reports an error for this attribute (hardware or server side).",
    "INVALID_QUALITY": "The device answers but has no valid value for this attribute right now.",
    "NOT_WRITABLE": "The interface offers a 'Set' button for an attribute Tango declares read-only.",
    "CONFIG_ENCODING": "PyTango 10.3 cannot decode the latin-1 text (unit) of this attribute's configuration. "
                       "The value is read anyway; type and writability come from the read, the unit from "
                       "the undecodable bytes. Not a problem of the device.",
}


def _dev_errors(exc):
    args = getattr(exc, "args", ()) or ()
    return [a for a in args if hasattr(a, "desc") and hasattr(a, "reason")]


def describe(exc):
    """-> (category, reason, text). `text` is one line, without the Tango origin/stack."""
    errors = _dev_errors(exc)
    if errors:
        reasons = [str(e.reason) for e in errors]
        descs = [" ".join(str(e.desc).split()) for e in errors]
        reason = reasons[0]
        text = descs[0]
        if len(descs) > 1 and descs[-1] != descs[0]:
            text = "%s  <-  %s" % (descs[-1], descs[0])     # outermost message first, cause second
        haystack = " ".join(reasons + descs).lower()
    else:
        reason = type(exc).__name__
        text = " ".join(str(exc).split()) or reason
        haystack = (reason + " " + text).lower()
    category = getattr(exc, "category", None)
    if not category:
        category = "OTHER"
        for name, needles in _RULES:
            if any(n in haystack for n in needles):
                category = name
                break
        if category == "OTHER" and errors:
            category = "READ_FAILED"
    return category, reason, text


def short(exc):
    category, reason, text = describe(exc)
    return "%s: %s" % (reason, text)


def is_connection_error(exc):
    return describe(exc)[0] in CONNECTION_CATEGORIES


class TangoAccessError(Exception):
    """Raised by this package (not by Tango) with a ready-made category."""

    def __init__(self, category, message):
        super(TangoAccessError, self).__init__(message)
        self.category = category


class ReadOnlyError(Exception):
    """Raised when an action is attempted while the read-only switch is on."""


class InterlockError(ReadOnlyError):
    """Raised when an exclusive group (HU60 / HU256) forbids acting on a device.
    A kind of ReadOnlyError: every place that handles a refusal handles this one too."""
