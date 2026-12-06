#
# This file is part of snmpsim software.
#
# Copyright (c) 2010-2019, Ilya Etingof <etingof@gmail.com>
# License: https://www.pysnmp.com/snmpsim/license.html
#
# What the variation modules share to check the parameters of a record
#
# A variation module may define `check(oid, tag, value)`, which returns the
# problems of a record of its own as a list of (severity, message) pairs.
# snmpsim-lint-records runs it without initialising the module: it must not
# open files or connections, send anything or start programs. A module reads
# the parameters of a record in `check` with the very function `variate`
# reads them with, so that the two cannot tell different stories.
#
from snmpsim.error import SnmpsimError
from snmpsim.record.snmprec import SnmprecRecord
from snmpsim.utils import split

ERROR = "ERROR"
WARNING = "WARNING"

# the comparisons of a vlist or a tlist
COMPARISONS = "eq", "lt", "gt"


def pairs(module, value):
    """The key=value pairs of a record, as a dictionary

    An empty pair, as a comma at the end makes, is passed over.
    """
    settings = {}

    for pair in split(value, ","):
        if not pair:
            continue

        items = split(pair, "=")

        if len(items) != 2:
            raise SnmpsimError('%s: "%s" is not in key=value form' % (module, pair))

        settings[items[0]] = items[1]

    return settings


def groups(module, name, text, arity):
    """The items of a vlist or a tlist, checked to be whole groups of `arity`"""
    items = split(text, ":")

    if len(items) % arity:
        raise SnmpsimError(
            '%s: %s "%s" is not made of groups of %d' % (module, name, text, arity)
        )

    return items


def from_hex(tag, hexvalue):
    """The octets of a hexvalue, the way a record of type `tag` writes them

    The responder reads what a module answers with as it reads the value of
    a plain record: as hex digits if the type has the `x` flag, as text with
    Python escapes if it has the `e` flag. A hexvalue is the octets of the
    value whatever the flag; snmpsim-record-commands writes one for a type
    with the `x` flag.
    """
    octets = [int(hexvalue[x : x + 2], 16) for x in range(0, len(hexvalue), 2)]

    # int() reads a sign as well
    if any(x < 0 for x in octets):
        raise SnmpsimError('hexvalue "%s" is not hex digits' % hexvalue)

    _, flag = SnmprecRecord.unpack_tag(tag)

    if flag == "x":
        return "".join(["%.2x" % x for x in octets])

    if flag == "e":
        return "".join([chr(x) for x in octets]).replace("\\", "\\\\")

    return octets


def raw_pairs(value):
    """The key=value pairs of a record that are in that form, as text"""
    settings = {}

    for pair in split(value, ","):
        items = split(pair, "=")

        if len(items) == 2:
            settings[items[0]] = items[1]

    return settings


def evaluates(module, tag, settings):
    """An error if the value a record answers with is not one of its type

    `settings` are the parameters as the module's `parse` reads them: the
    module answers with their `value`, made of `hexvalue` where there is
    one, and the responder makes it a value of the record's type just as it
    makes one of the value of a plain record.
    """
    if "value" not in settings:
        return []

    try:
        SnmprecRecord().evaluate_value(None, tag, settings["value"])

    except Exception as exc:
        name = "hexvalue" if "hexvalue" in settings else "value"

        return [
            (
                ERROR,
                '%s: %s "%s" cannot be served as type %s: %s'
                % (module, name, settings[name], tag, exc),
            )
        ]

    return []


def keys(value):
    """The keys of the key=value pairs of a record, split as the modules do"""
    return [split(pair, "=")[0] for pair in split(value, ",") if pair]


def unknown_keys(module, value, known):
    """A warning for every key the module does not read"""
    return [
        (WARNING, '%s: unknown parameter "%s", ignored' % (module, key))
        for key in keys(value)
        if key not in known
    ]


def named(module, exc):
    """The message of an exception, with the module's name in front once"""
    message = "%s" % exc

    if message.startswith(module + ":"):
        return message

    return "%s: %s" % (module, message)


def comparisons(module, name, text, arity):
    """A warning for every comparison of a vlist or a tlist the module skips

    The list is a run of `arity` long groups, `comparison:value[:result]`
    each; a group whose comparison is not one of eq, lt and gt is logged
    and skipped by the module.
    """
    items = split(text, ":")

    return [
        (
            WARNING,
            '%s: unknown comparison "%s" in %s, ignored' % (module, item, name),
        )
        for item in items[::arity]
        if item not in COMPARISONS
    ]


def statuses(module, text, known, outcome):
    """A warning for every error of a comparison:value:error list not known"""
    items = split(text, ":")

    return [
        (WARNING, '%s: unknown status "%s" in vlist, %s' % (module, item, outcome))
        for item in items[2::3]
        if item.lower() not in known
    ]
