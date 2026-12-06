#
# This file is part of snmpsim software.
#
# Copyright (c) 2010-2019, Ilya Etingof <etingof@gmail.com>
# License: https://www.pysnmp.com/snmpsim/license.html
#
import random
import time

from snmpsim import error
from snmpsim import log
from snmpsim.grammar.snmprec import SnmprecGrammar
from snmpsim.record.snmprec import SnmprecRecord
from snmpsim.variation_check import ERROR
from snmpsim.variation_check import comparisons
from snmpsim.variation_check import evaluates
from snmpsim.variation_check import groups
from snmpsim.variation_check import named
from snmpsim.variation_check import pairs
from snmpsim.variation_check import raw_pairs
from snmpsim.variation_check import unknown_keys

KEYS = "value", "hexvalue", "wait", "deviation", "vlist", "tlist"


def init(**context):
    random.seed()


def parse(tag, value):
    """Read the parameters of a record into a dictionary"""
    settings = pairs("delay", value)

    if "hexvalue" in settings:
        settings["value"] = [
            int(settings["hexvalue"][x : x + 2], 16)
            for x in range(0, len(settings["hexvalue"]), 2)
        ]

    if "wait" in settings:
        settings["wait"] = float(settings["wait"])

    else:
        settings["wait"] = 500.0

    if "deviation" in settings:
        settings["deviation"] = float(settings["deviation"])

    else:
        settings["deviation"] = 0.0

    if "vlist" in settings:
        vlist = {}

        items = groups("delay", "vlist", settings["vlist"], 3)

        while items:
            o, v, d = items[:3]

            items = items[3:]

            d = int(d)

            type_tag, _ = SnmprecRecord.unpack_tag(tag)

            v = SnmprecGrammar.TAG_MAP[type_tag](v)

            if o not in vlist:
                vlist[o] = {}

            if o == "eq":
                vlist[o][v] = d

            elif o in ("lt", "gt"):
                vlist[o] = v, d

            else:
                log.info("delay: bad vlist syntax: %s" % settings["vlist"])

        settings["vlist"] = vlist

    if "tlist" in settings:
        tlist = {}

        items = groups("delay", "tlist", settings["tlist"], 3)

        while items:
            o, v, d = items[:3]

            items = items[3:]

            v = int(v)
            d = int(d)

            if o not in tlist:
                tlist[o] = {}

            if o == "eq":
                tlist[o][v] = d

            elif o in ("lt", "gt"):
                tlist[o] = v, d

            else:
                log.info("delay: bad tlist syntax: %s" % settings["tlist"])

        settings["tlist"] = tlist

    return settings


def check(oid, tag, value):
    """The problems of a record, for snmpsim-lint-records"""
    problems = unknown_keys("delay", value, KEYS)

    for name in "vlist", "tlist":
        text = raw_pairs(value).get(name)

        if text:
            problems.extend(comparisons("delay", name, text, 3))

    try:
        settings = parse(tag, value)

    except Exception as exc:
        problems.append((ERROR, named("delay", exc)))
        return problems

    problems.extend(evaluates("delay", tag, settings))

    return problems


def variate(oid, tag, value, **context):
    if not context["nextFlag"] and not context["exactMatch"]:
        return context["origOid"], tag, context["errorStatus"]

    if "settings" not in recordContext:
        recordContext["settings"] = parse(tag, value)

    if context["setFlag"] and "vlist" in recordContext["settings"]:
        if (
            "eq" in recordContext["settings"]["vlist"]
            and context["origValue"] in recordContext["settings"]["vlist"]["eq"]
        ):
            delay = recordContext["settings"]["vlist"]["eq"][context["origValue"]]

        elif (
            "lt" in recordContext["settings"]["vlist"]
            and context["origValue"] < recordContext["settings"]["vlist"]["lt"][0]
        ):
            delay = recordContext["settings"]["vlist"]["lt"][1]

        elif (
            "gt" in recordContext["settings"]["vlist"]
            and context["origValue"] > recordContext["settings"]["vlist"]["gt"][0]
        ):
            delay = recordContext["settings"]["vlist"]["gt"][1]

        else:
            delay = recordContext["settings"]["wait"]

    elif "tlist" in recordContext["settings"]:
        now = int(time.time())
        if (
            "eq" in recordContext["settings"]["tlist"]
            and now == recordContext["settings"]["tlist"]["eq"]
        ):
            delay = recordContext["settings"]["tlist"]["eq"][now]

        elif (
            "lt" in recordContext["settings"]["tlist"]
            and now < recordContext["settings"]["tlist"]["lt"][0]
        ):
            delay = recordContext["settings"]["tlist"]["lt"][1]

        elif (
            "gt" in recordContext["settings"]["tlist"]
            and now > recordContext["settings"]["tlist"]["gt"][0]
        ):
            delay = recordContext["settings"]["tlist"]["gt"][1]

        else:
            delay = recordContext["settings"]["wait"]

    else:
        delay = recordContext["settings"]["wait"]

    # settings are floats, and randrange() takes whole numbers only
    deviation = int(recordContext["settings"]["deviation"])
    if deviation:
        delay += random.randrange(-deviation, deviation)

    if delay < 0:
        delay = 0

    elif delay > 99999:
        log.info("delay: dropping response for %s" % oid)
        raise error.NoDataNotification()

    log.info("delay: waiting %d milliseconds for %s" % (delay, oid))

    time.sleep(delay / 1000)  # ms

    if context["setFlag"] or "value" not in recordContext["settings"]:
        return oid, tag, context["origValue"]

    else:
        return oid, tag, recordContext["settings"]["value"]


def record(oid, tag, value, **context):
    if context["stopFlag"]:
        raise error.NoDataNotification()

    tag += ":delay"
    if "hexvalue" in context:
        text_value = "hexvalue=" + context["hexvalue"]

    else:
        text_value = "value=" + value

    text_value += ",wait=%d" % int((time.time() - context["reqTime"]) * 1000)  # ms

    if "options" in context:
        text_value += "," + context["options"]

    return oid, tag, text_value


def shutdown(**context):
    pass
