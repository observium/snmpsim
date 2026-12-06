#
# This file is part of snmpsim software.
#
# Copyright (c) 2010-2019, Ilya Etingof <etingof@gmail.com>
# License: https://www.pysnmp.com/snmpsim/license.html
#
# Managed value variation module: simulate a numeric value
#
# Valid values in module options are:
#
#   2  - Integer
#   65 - Counter32
#   66 - Gauge32
#   67 - TimeTicks
#   70 - Counter64
#
# A record may be an OCTET STRING (4) as well: it is served the number as
# text with two digits after the point.
#
import math
import random
import time

from pysnmp.proto import rfc1902

from snmpsim import error
from snmpsim import log
from snmpsim.record.snmprec import SnmprecRecord
from snmpsim.utils import split
from snmpsim.variation_check import ERROR
from snmpsim.variation_check import named
from snmpsim.variation_check import pairs
from snmpsim.variation_check import unknown_keys

BOOTED = time.time()

INTEGER_TYPES = {
    rfc1902.Counter32.tagSet,
    rfc1902.Counter64.tagSet,
    rfc1902.TimeTicks.tagSet,
    rfc1902.Gauge32.tagSet,
    rfc1902.Integer.tagSet,
}

# the types of the records that hold a number
NUMBER_TAGS = "2", "65", "66", "67", "70"

# settings that switch a feature on or off, the rest are numbers to compute with
FLAGS = "atime", "wrap", "cumulative"

KEYS = (
    "min",
    "max",
    "initial",
    "function",
    "rate",
    "scale",
    "offset",
    "deviation",
) + FLAGS


def init(**context):
    if context["mode"] == "variating":
        random.seed()

    if context["mode"] == "recording":
        # the settings stay empty unless every option parses: a failed
        # initialization does not stop the recorder, and it must not
        # record with half of the options applied
        moduleContext["settings"] = {}

        settings = {}

        # no options at all is the same as every option left out: the
        # defaults below apply either way
        options = split(context["options"], ",") if context["options"] else []

        for x in options:
            # only the first colon separates the key: a value may
            # contain colons of its own
            k, separator, v = x.partition(":")

            if not separator:
                raise error.SnmpsimError(
                    'numeric: option "%s" is not in key:value form' % x
                )

            if k == "addon":
                settings.setdefault(k, []).append(v)

            else:
                settings[k] = v

        if "iterations" in settings:
            try:
                iterations = int(settings["iterations"])

            except ValueError:
                raise error.SnmpsimError(
                    'numeric: option "iterations:%s" is not a whole number'
                    % settings["iterations"]
                )

            # no reason for more than one
            settings["iterations"] = 1 if iterations else 0

        try:
            settings["period"] = float(settings.get("period", 10.0))

        except ValueError:
            raise error.SnmpsimError(
                'numeric: option "period:%s" is not a number' % settings["period"]
            )

        settings.setdefault("taglist", "2-65-66-67-70")

        moduleContext["settings"] = settings


def parse(tag, value):
    """Read the parameters of a record into a dictionary"""
    # a record may carry no parameters at all: it runs on the defaults
    settings = pairs("numeric", value)

    for k in settings:
        if k != "function":
            try:
                settings[k] = float(settings[k])

            except ValueError:
                raise error.SnmpsimError(
                    'numeric: "%s=%s" is not a number' % (k, settings[k])
                )

    # a flag set to zero is off, the same as a flag left out
    for k in FLAGS:
        if not settings.get(k):
            settings.pop(k, None)

    if "min" not in settings:
        settings["min"] = 0

    if "max" not in settings:
        if tag == "70":
            settings["max"] = 0xFFFFFFFFFFFFFFFF

        else:
            settings["max"] = 0xFFFFFFFF

    if "rate" not in settings:
        settings["rate"] = 1

    if "function" in settings:
        f = split(settings["function"], "%")

        function = getattr(math, f[0], None)

        if not callable(function):
            raise error.SnmpsimError(
                'numeric: "%s" is not a function of the math module' % f[0]
            )

        for x in f[1:]:
            if x != "<time>":
                try:
                    float(x)

                except ValueError:
                    raise error.SnmpsimError(
                        'numeric: argument "%s" of the function is neither a '
                        "number nor <time>" % x
                    )

        settings["function"] = function, f[1:]

    else:
        settings["function"] = lambda x: x, ()

    return settings


def answer(tag, number):
    """What the responder is to make a value of the record's type of"""
    # a number in a string is a DisplayString such as laLoad, which net-snmp
    # writes with two digits after the point
    if tag == "4":
        return "%.2f" % number

    # a whole number, such as the default `max`, is a length to the other
    # string types: they would make that many zero octets of it
    if tag not in NUMBER_TAGS:
        raise error.SnmpsimError(
            'numeric: type "%s" does not hold the numbers it makes' % tag
        )

    return number


def check(oid, tag, value):
    """The problems of a record, for snmpsim-lint-records"""
    problems = unknown_keys("numeric", value, KEYS)

    try:
        settings = parse(tag, value)

    except Exception as exc:
        problems.append((ERROR, named("numeric", exc)))
        return problems

    try:
        SnmprecRecord().evaluate_value(None, tag, answer(tag, float(settings["min"])))

    except Exception as exc:
        problems.append((ERROR, named("numeric", exc)))

    return problems


def variate(oid, tag, value, **context):
    if not context["nextFlag"] and not context["exactMatch"]:
        return context["origOid"], tag, context["errorStatus"]

    if context["setFlag"]:
        return context["origOid"], tag, context["errorStatus"]

    if "settings" not in recordContext:
        recordContext["settings"] = parse(tag, value)

    vold, told = (
        recordContext["settings"].get("initial", recordContext["settings"]["min"]),
        BOOTED,
    )

    if "cumulative" in recordContext["settings"]:
        if "value" not in recordContext:
            recordContext["value"] = vold, told

        vold, told = recordContext["value"]

    tnow = time.time()

    if "atime" in recordContext["settings"]:
        t = tnow

    else:
        t = tnow - BOOTED

    f, args = recordContext["settings"]["function"]

    _args = []

    if args:
        for x in args:
            if x == "<time>":
                _args.append(t * recordContext["settings"]["rate"])

            else:
                _args.append(float(x))

    else:
        _args.append(t * recordContext["settings"]["rate"])

    v = f(*_args)

    if "scale" in recordContext["settings"]:
        v *= recordContext["settings"]["scale"]

    if "offset" in recordContext["settings"]:
        if "cumulative" in recordContext["settings"]:
            rate = recordContext["settings"]["rate"]
            v += recordContext["settings"]["offset"] * (tnow - told) * rate

        else:
            v += recordContext["settings"]["offset"]

    # settings are floats, and randrange() takes whole numbers only
    deviation = int(recordContext["settings"].get("deviation", 0))
    if deviation:
        v += random.randrange(-deviation, deviation)

    if "cumulative" in recordContext["settings"]:
        v = max(v, 0)

    v += vold

    if v < recordContext["settings"]["min"]:
        v = recordContext["settings"]["min"]

    elif v > recordContext["settings"]["max"]:
        if "wrap" in recordContext["settings"]:
            v %= recordContext["settings"]["max"]
            v += recordContext["settings"]["min"]

        else:
            v = recordContext["settings"]["max"]

    if "cumulative" in recordContext["settings"]:
        recordContext["value"] = v, tnow

    return oid, tag, answer(tag, v)


def record(oid, tag, value, **context):
    if "started" not in moduleContext:
        moduleContext["started"] = time.time()

    if "iterations" not in moduleContext:
        moduleContext["iterations"] = min(
            1, moduleContext["settings"].get("iterations", 0)
        )

    # single-run recording

    iterations = moduleContext["settings"].get("iterations")
    if not iterations:
        if context["origValue"].tagSet not in INTEGER_TYPES:
            if "hextag" in context:
                tag = context["hextag"]

            if "hexvalue" in context:
                value = context["hexvalue"]

            return oid, tag, value

        if (
            "taglist" not in moduleContext["settings"]
            or tag not in moduleContext["settings"]["taglist"]
        ):
            return oid, tag, value

        value = "initial=%s" % value

        if context["origValue"].tagSet == rfc1902.TimeTicks.tagSet:
            value += ",rate=100"

        elif context["origValue"].tagSet == rfc1902.Integer.tagSet:
            value += ",rate=0"

        return oid, tag + ":numeric", value

    # multiple-iteration recording

    if oid not in moduleContext:
        settings = {"initial": value}

        if context["origValue"].tagSet == rfc1902.TimeTicks.tagSet:
            settings["rate"] = 100

        elif context["origValue"].tagSet == rfc1902.Integer.tagSet:
            settings["rate"] = 0  # may be constants

        if "addon" in moduleContext["settings"]:
            settings.update(
                dict([split(x, "=") for x in moduleContext["settings"]["addon"]])
            )

        moduleContext[oid] = {}

        moduleContext[oid]["settings"] = settings

    if moduleContext["iterations"]:
        if context["stopFlag"]:  # switching to final iteration
            log.info(
                "numeric: %s iterations " "remaining" % moduleContext["iterations"]
            )

            moduleContext["iterations"] -= 1
            moduleContext["started"] = time.time()

            running = time.time() - moduleContext["started"]
            wait = max(0, float(moduleContext["settings"]["period"]) - running)

            raise error.MoreDataNotification(period=wait)

        else:  # storing values on first iteration
            moduleContext[oid]["time"] = time.time()
            moduleContext[oid]["value"] = context["origValue"]

            if "hexvalue" in moduleContext[oid]:
                moduleContext[oid]["hexvalue"] = context["hexvalue"]

            if "hextag" in moduleContext[oid]:
                moduleContext[oid]["hextag"] = context["hextag"]

            raise error.NoDataNotification()
    else:
        if context["stopFlag"]:
            raise error.NoDataNotification()

        if "value" in moduleContext[oid]:
            if context["origValue"].tagSet not in INTEGER_TYPES:
                if "hextag" in moduleContext[oid]:
                    tag = moduleContext[oid]["hextag"]

                if "hexvalue" in moduleContext[oid]:
                    value = moduleContext[oid]["hexvalue"]

                return oid, tag, value

            if tag not in moduleContext["settings"]["taglist"]:
                return oid, tag, moduleContext[oid]["value"]

            diff = int(context["origValue"]) - int(moduleContext[oid]["value"])
            runtime = time.time() - moduleContext[oid]["time"]
            moduleContext[oid]["settings"]["rate"] = diff / runtime

            tag += ":numeric"
            value = ",".join(
                [f"{k}={v}" for k, v in moduleContext[oid]["settings"].items()]
            )

            return oid, tag, value

        else:
            raise error.NoDataNotification()


def shutdown(**context):
    pass
