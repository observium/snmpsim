#
# This file is part of snmpsim software.
#
# License: https://www.pysnmp.com/snmpsim/license.html
#
# Managed value variation module: values that look like a working device
#
# A record gives the parameters of a generator, and the value served is a
# function of the wall clock alone. Nothing is kept between requests, so a
# restarted responder goes on from where the old one would have been, and
# two responders serving the same recording agree.
#
# Record value, comma separated key=value pairs:
#
#   kind=counter  initial, rate (units per second), bits (32/64), phase
#   kind=wave     base, amplitude, multiplier, phase, period
#   kind=pdu      quantity, index, multiplier, value
#   kind=ups      quantity, index, side, multiplier, line_voltage, value
#
# Module options, comma separated key:value pairs:
#
#   static:1      serve the value each record is centred on, time stands still
#   epoch:N       the moment counters start from, seconds of UNIX time
#   period:N      seconds the slow swing of a sensor or a power reading takes,
#                 a day by default
#
import math
import time

from snmpsim import error
from snmpsim.utils import split
from snmpsim.variation_check import ERROR

# 2026-01-01 00:00:00 UTC. Counters grow from this moment, not from the start
# of the responder: a restart must not take them back.
EPOCH = 1767225600

# seconds the slow swing takes
PERIOD = 86400.0

# The rate of a counter swings over a day whatever the period option says:
# the option is there to be changed, and a counter whose swing changed its
# length would land somewhere else, behind where it was as likely as not.
COUNTER_PERIOD = 86400.0

# A faster swing on top of the slow one, in whole turns of it so that the sum
# repeats, and its share of the amplitude.
RIPPLE_TURNS = 11
RIPPLE_SHARE = 0.2

# How far the rate of a counter that has a phase swings around its mean. Well
# under one: the rate stays positive, and the counter never goes back.
COUNTER_DEPTH = 0.3

# The swings of a power device, as shares of the value: load, mains voltage,
# the voltage a UPS makes, frequency. Each has a phase of its own, and all
# the records of a recording share them, which keeps their sums right.
LOAD_SWING = 0.05, 0.0
VOLTAGE_SWING = 0.01, 1.7
REGULATED_SWING = 0.002, 4.1
FREQUENCY_SWING = 0.001, 3.1

NOMINAL_VOLTAGE = 230.0
NOMINAL_FREQUENCY = 50.0

# The UPS the built-in model describes: three phases, a third of 200 kVA in
# apparent power at the output, shared not quite evenly between them.
UPS_PHASE_LOAD = 22000.0
UPS_PHASE_SHARE = {1: 1.04, 2: 0.97, 3: 0.99}
UPS_PHASE_VOLTAGE = {1: 1.0, 2: 0.996, 3: 1.004}
UPS_OUTPUT_POWER_FACTOR = 0.7
UPS_INPUT_POWER_FACTOR = 0.99
UPS_EFFICIENCY = 0.96

KINDS = "counter", "wave", "pdu", "ups"

QUANTITIES = (
    "voltage",
    "frequency",
    "current",
    "power",
    "apower",
    "rpower",
    "powerfactor",
    "crestfactor",
)

SIDES = "main", "bypass", "output"

# the parameters each kind takes, kind itself left out
PARAMETERS = {
    "counter": ("initial", "rate", "bits", "phase"),
    "wave": ("base", "amplitude", "multiplier", "phase", "period"),
    "pdu": ("quantity", "index", "multiplier", "value"),
    "ups": ("quantity", "index", "side", "multiplier", "line_voltage", "value"),
}

SWITCHED_ON = "", "1", "yes", "on", "true"
SWITCHED_OFF = "0", "no", "off", "false"

# what a value of each type may be
RANGES = {
    "2": (-0x80000000, 0x7FFFFFFF),
    "65": (0, 0xFFFFFFFF),
    "66": (0, 0xFFFFFFFF),
    "67": (0, 0xFFFFFFFF),
    "70": (0, 0xFFFFFFFFFFFFFFFF),
}


def init(**context):
    # The settings are there only once every option has been read: with
    # some of them applied and the rest not, a responder asked to stand
    # still would serve values that move. Without them no record is served.
    moduleContext.pop("settings", None)

    settings = {"static": False, "epoch": EPOCH, "period": PERIOD}

    options = context["options"] if context["mode"] == "variating" else ""

    for option in split(options, ",") if options else ():
        key, _, text = option.strip().partition(":")
        text = text.strip()

        if not key:
            continue

        if key == "static":
            if text.lower() in SWITCHED_ON:
                settings["static"] = True

            elif text.lower() in SWITCHED_OFF:
                settings["static"] = False

            else:
                raise error.SnmpsimError(
                    'realistic: option "static:%s" is neither 1 nor 0' % text
                )

            continue

        if key not in ("epoch", "period"):
            raise error.SnmpsimError('realistic: unknown option "%s"' % key)

        try:
            number = float(text)

        except ValueError:
            number = math.nan

        if not math.isfinite(number):
            raise error.SnmpsimError(
                'realistic: option "%s:%s" is not a number' % (key, text)
            )

        if key == "period" and number < 1:
            raise error.SnmpsimError("realistic: the period is under a second")

        settings[key] = number

    moduleContext["settings"] = settings


def swing(elapsed, period, phase):
    """Where a value is between -1 and 1 of its amplitude at this moment."""
    angle = 2 * math.pi * elapsed / period

    return (1 - RIPPLE_SHARE) * math.sin(angle + phase) + RIPPLE_SHARE * math.sin(
        RIPPLE_TURNS * angle + 2.3 * phase
    )


def parse(oid, tag, value):
    """Read the parameters of a record, checked, into a dictionary."""

    def fail(reason):
        raise error.SnmpsimError("realistic: %s at %s" % (reason, oid))

    if tag not in RANGES:
        fail('type "%s" is not a number' % tag)

    settings = {}

    for pair in split(value, ","):
        if not pair:
            continue

        key, separator, text = pair.partition("=")

        if not separator:
            fail('"%s" is not in key=value form' % pair)

        settings[key.strip()] = text.strip()

    kind = settings.pop("kind", None)

    if kind not in KINDS:
        fail('unknown kind "%s"' % kind)

    for key in settings:
        # a parameter misspelt would be one left out, and nobody told
        if key not in PARAMETERS[kind]:
            fail('a %s record has no parameter "%s"' % (kind, key))

    def finite(text):
        value = float(text)

        if not math.isfinite(value):
            raise ValueError(text)

        return value

    def number(key, default=None, whole=False):
        text = settings.get(key)

        if text is None:
            if default is None:
                fail('a %s record has no "%s"' % (kind, key))

            return default

        try:
            # a whole number is read as one: a 64-bit counter has more
            # digits than a float keeps
            return int(text) if whole else finite(text)

        except ValueError:
            try:
                return int(finite(text))

            except ValueError:
                fail('"%s=%s" is not a number' % (key, text))

    parsed = {"kind": kind}

    if kind == "counter":
        parsed["initial"] = number("initial", 0, whole=True)
        parsed["rate"] = number("rate", 0.0)

        if parsed["initial"] < 0:
            fail("a counter is not below zero, and the initial value is")

        if parsed["rate"] < 0:
            fail("a counter does not go back, and the rate is negative")

        bits = number("bits", 64 if tag == "70" else 32, whole=True)

        if bits not in (32, 64):
            fail('"bits=%s" is neither 32 nor 64' % bits)

        # no more than the type has room for
        parsed["modulo"] = min(1 << bits, RANGES[tag][1] + 1)

        if "phase" in settings:
            parsed["phase"] = number("phase")

    elif kind == "wave":
        parsed["base"] = number("base")
        parsed["amplitude"] = number("amplitude", 0.0)
        parsed["phase"] = number("phase", 0.0)

        if "period" in settings:
            parsed["period"] = number("period")

            if parsed["period"] < 1:
                fail("the period is under a second")

    else:
        parsed["quantity"] = settings.get("quantity")

        if parsed["quantity"] not in QUANTITIES:
            fail('unknown quantity "%s"' % parsed["quantity"])

        parsed["index"] = number("index", 0, whole=True)
        parsed["side"] = settings.get("side", "output")

        if parsed["side"] not in SIDES:
            fail('unknown side "%s"' % parsed["side"])

        if kind == "ups" and parsed["index"] not in (0, 1, 2, 3):
            fail('a UPS has phases 1 to 3, not "%s"' % parsed["index"])

        parsed["line_voltage"] = bool(number("line_voltage", 0.0))

        if "value" in settings:
            parsed["value"] = number("value")

    if kind != "counter":
        parsed["multiplier"] = number("multiplier", 1.0)

        if parsed["multiplier"] <= 0:
            fail("the multiplier is not above zero")

    return parsed


def check(oid, tag, value):
    """The problems of a record, for snmpsim-lint-records"""
    try:
        parse(oid, tag, value)

    except error.SnmpsimError as exc:
        return [(ERROR, "%s" % exc)]

    return []


def counter(settings, elapsed):
    travelled = elapsed

    if "phase" in settings:
        # the rate swings around its mean, and this is its integral: what
        # the swing has added to the time gone since the epoch
        phase = settings["phase"]
        turn = 2 * math.pi / COUNTER_PERIOD

        travelled += (
            COUNTER_DEPTH / turn * (math.cos(phase) - math.cos(turn * elapsed + phase))
        )

    value = settings["initial"] + int(settings["rate"] * travelled)

    return value % settings["modulo"]


def wave(settings, elapsed, period, static):
    value = settings["base"]

    if not static:
        value += settings["amplitude"] * swing(
            elapsed, settings.get("period", period), settings["phase"]
        )

    return value / settings["multiplier"]


def swings(elapsed, period, static):
    """The load, both voltages and the frequency of a power device, around 1."""
    if static:
        return 1.0, 1.0, 1.0, 1.0

    return tuple(
        1 + share * swing(elapsed, period, phase)
        for share, phase in (
            LOAD_SWING,
            VOLTAGE_SWING,
            REGULATED_SWING,
            FREQUENCY_SWING,
        )
    )


def centred(settings, load, voltage, regulated, frequency):
    """A recorded value moved the way its quantity moves.

    The powers follow the current and the voltage both, so that a current
    times a voltage stays the apparent power, and what a device adds up
    from its parts stays their sum. A value of zero stays zero.
    """
    quantity = settings["quantity"]

    if settings["kind"] == "ups" and settings["side"] == "output":
        voltage = regulated

    if quantity == "voltage":
        factor = voltage

    elif quantity == "current":
        factor = load

    elif quantity in ("power", "apower", "rpower"):
        factor = load * voltage

    elif quantity == "frequency":
        factor = frequency

    else:
        factor = 1.0

    return settings["value"] * factor


def pdu(settings, load, voltage, regulated, frequency):
    """A PDU nothing is known of: mains at its input, and no load."""
    quantity = settings["quantity"]

    if quantity == "voltage":
        return NOMINAL_VOLTAGE * voltage

    if quantity == "frequency":
        return NOMINAL_FREQUENCY * frequency

    return 0.0


def ups_phase(quantity, side, phase, line_voltage, load, voltage, regulated):
    """One quantity of one phase of the model UPS, in its own unit."""
    apparent = UPS_PHASE_LOAD * UPS_PHASE_SHARE[phase] * load
    power = apparent * UPS_OUTPUT_POWER_FACTOR
    power_factor = UPS_OUTPUT_POWER_FACTOR

    if side == "output":
        volts = NOMINAL_VOLTAGE * regulated

    else:
        # The rectifier takes what the load does and its own losses, at a
        # power factor of its own. The bypass is given the same figures.
        volts = NOMINAL_VOLTAGE * UPS_PHASE_VOLTAGE[phase] * voltage
        power = power / UPS_EFFICIENCY
        power_factor = UPS_INPUT_POWER_FACTOR
        apparent = power / power_factor

    if quantity == "voltage":
        return volts * math.sqrt(3) if line_voltage else volts

    if quantity == "current":
        return apparent / volts

    if quantity == "apower":
        return apparent

    if quantity == "power":
        return power

    if quantity == "rpower":
        return math.sqrt(apparent**2 - power**2)

    if quantity == "powerfactor":
        return power_factor

    # no model of the shape of the current
    return 0.0


def ups(settings, load, voltage, regulated, frequency):
    quantity = settings["quantity"]

    if quantity == "frequency":
        return NOMINAL_FREQUENCY * frequency

    def phase(index):
        return ups_phase(
            quantity,
            settings["side"],
            index,
            settings["line_voltage"],
            load,
            voltage,
            regulated,
        )

    if settings["index"]:
        return phase(settings["index"])

    # index 0 is the unit as a whole
    if quantity in ("power", "apower", "rpower", "current"):
        return sum(phase(index) for index in UPS_PHASE_SHARE)

    return phase(1)


def variate(oid, tag, value, **context):
    if not context["nextFlag"] and not context["exactMatch"]:
        return context["origOid"], tag, context["errorStatus"]

    if context["setFlag"]:
        return context["origOid"], tag, context["errorStatus"]

    if "settings" not in moduleContext:
        raise error.SnmpsimError(
            "realistic: the module options were not understood, see the "
            "start of the log; %s is not served" % oid
        )

    if "settings" not in recordContext:
        recordContext["settings"] = parse(oid, tag, value)

    settings = recordContext["settings"]
    options = moduleContext["settings"]

    static, period = options["static"], options["period"]

    # Whole seconds: the variables of one request, and the records of one
    # device that add up to each other, are read at the same moment unless
    # the second ends between two of them.
    elapsed = 0 if static else int(time.time()) - options["epoch"]

    kind = settings["kind"]

    if kind == "counter":
        return oid, tag, counter(settings, elapsed)

    if kind == "wave":
        number = wave(settings, elapsed, period, static)

    else:
        moment = swings(elapsed, period, static)

        if "value" in settings:
            # recorded as served: the multiplier is in it already
            number = centred(settings, *moment)

        else:
            model = pdu if kind == "pdu" else ups
            number = model(settings, *moment) / settings["multiplier"]

    low, high = RANGES[tag]

    # cut to the type first: a tiny multiplier makes a number without end
    number = min(max(number, low), high)

    # halves go up, as a device rounds them
    return oid, tag, min(max(math.floor(number + 0.5), low), high)


def shutdown(**context):
    pass
