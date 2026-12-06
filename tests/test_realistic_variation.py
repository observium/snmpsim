"""The realistic variation module: values that are a function of the clock.

A record carries the parameters of a generator. What is served depends on
the wall clock alone, so the clock is set here, and a responder is asked
only for what does not depend on it: the module switched to static.
"""
import math
import os
import types

import pytest
from pysnmp.hlapi.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    bulk_cmd,
    get_cmd,
    next_cmd,
)

import snmpsim
from snmpsim import error

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(os.path.dirname(snmpsim.__file__), "variation", "realistic.py")
PORT_NUMBER = 1697

OID = "1.3.6.1.4.1.99999.7.1.0"
DAY = 86400


class Realistic:
    """The module loaded the way the responder does, with a clock to set."""

    def __init__(self, options=""):
        self.now = 0.0
        self.ctx = {"path": MODULE, "moduleContext": {}}

        with open(MODULE) as fl:
            exec(compile(fl.read(), MODULE, "exec"), self.ctx)

        self.ctx["time"] = types.SimpleNamespace(time=lambda: self.now)
        self.ctx["init"](mode="variating", options=options)
        self.epoch = self.ctx["moduleContext"]["settings"]["epoch"]
        self.contexts = {}

    def at(self, elapsed):
        self.now = self.epoch + elapsed
        return self

    def value(self, tag, record, **context):
        # one record context per record, as the responder keeps them
        self.ctx["recordContext"] = self.contexts.setdefault((tag, record), {})

        call = dict(
            nextFlag=False,
            exactMatch=True,
            setFlag=False,
            origOid=OID,
            errorStatus=None,
        )
        call.update(context)

        return self.ctx["variate"](OID, tag, record, **call)[2]


def test_counter_grows_from_the_epoch_not_from_the_start():
    record = "kind=counter,initial=1000,rate=100,bits=32"

    assert Realistic().at(0).value("67", record) == 1000
    assert Realistic().at(60).value("67", record) == 7000

    # a responder that has been asked before, and one that has just started
    asked = Realistic()
    for elapsed in 10, 500, 3000:
        asked.at(elapsed).value("67", record)

    assert asked.at(3600).value("67", record) == Realistic().at(3600).value(
        "67", record
    )


def test_counter_of_64_bits_starts_over_past_them():
    record = "kind=counter,initial=%d,rate=1" % (2**64 - 5)

    assert Realistic().at(4).value("70", record) == 2**64 - 1
    assert Realistic().at(7).value("70", record) == 2


def test_counter_does_not_depend_on_the_period_option():
    record = "kind=counter,initial=0,rate=118750000.0,bits=64,phase=0.2"

    # the option is for trying things out: changing it must not move a
    # counter a manager has been reading
    assert Realistic("period:300").at(29416000).value("70", record) == Realistic().at(
        29416000
    ).value("70", record)


def test_counter_wraps_at_its_width():
    module = Realistic().at(10)

    wide = module.value("70", "kind=counter,initial=4545188584124,rate=8,bits=64")
    narrow = module.value("65", "kind=counter,initial=4545188584124,rate=8,bits=32")

    assert wide == 4545188584124 + 80
    assert narrow == wide % 2**32


def test_counter_of_32_bits_stays_in_its_type_whatever_the_bits_say():
    value = Realistic().at(10).value("65", "kind=counter,initial=4545188584124,bits=64")

    assert value == 4545188584124 % 2**32


def test_counter_keeps_every_digit_of_a_large_initial():
    initial = 2**63 + 12345

    assert Realistic().at(0).value("70", "kind=counter,initial=%d" % initial) == initial


def test_counter_with_a_phase_never_goes_back_and_keeps_the_mean_rate():
    module = Realistic()
    record = "kind=counter,initial=0,rate=1000.0,bits=64,phase=1.4"

    values = [module.at(second).value("70", record) for second in range(0, 2 * DAY, 60)]

    assert all(later > earlier for earlier, later in zip(values, values[1:]))

    # the swing adds nothing over a whole period
    assert module.at(DAY).value("70", record) == pytest.approx(1000 * DAY, rel=1e-9)

    # and it is a swing: an hour of it is not the mean hour
    steps = {later - earlier for earlier, later in zip(values, values[1:])}
    assert max(steps) > 1.2 * 60 * 1000
    assert min(steps) < 0.8 * 60 * 1000


def test_counters_sharing_a_phase_keep_their_ratio():
    module = Realistic().at(40000)

    octets = module.value("70", "kind=counter,rate=800000.0,bits=64,phase=0.6")
    packets = module.value("70", "kind=counter,rate=1000.0,bits=64,phase=0.6")

    assert octets / packets == pytest.approx(800, rel=1e-6)


def test_wave_stays_within_its_amplitude_and_moves():
    module = Realistic()
    record = "kind=wave,base=33.7,amplitude=1.18,multiplier=0.1,phase=4.8"

    values = [module.at(second).value("2", record) for second in range(0, DAY, 300)]

    assert min(values) >= round((33.7 - 1.18) / 0.1)
    assert max(values) <= round((33.7 + 1.18) / 0.1)
    assert max(values) - min(values) > 15


def test_wave_without_amplitude_is_a_constant():
    module = Realistic()
    record = "kind=wave,base=100,amplitude=0,multiplier=1.0,phase=0"

    assert {module.at(second).value("66", record) for second in range(0, DAY, 999)} == {
        100
    }


def test_wave_repeats_after_its_period():
    record = "kind=wave,base=50,amplitude=10,multiplier=0.01,phase=1"
    module = Realistic("period:600")

    assert module.at(123).value("2", record) == module.at(723).value("2", record)
    assert module.at(123).value("2", record) != module.at(423).value("2", record)

    # a record may have a period of its own
    own = record + ",period=60"
    assert module.at(7).value("2", own) == module.at(67).value("2", own)


def test_static_serves_what_a_record_is_centred_on():
    module = Realistic("static:1").at(12345)

    assert module.value("65", "kind=counter,initial=77,rate=100,phase=2") == 77
    assert module.value("2", "kind=wave,base=25,amplitude=5,multiplier=0.1") == 250
    assert module.value("2", "kind=pdu,quantity=current,index=4,value=722") == 722
    assert (
        module.value("2", "kind=ups,quantity=voltage,index=1,side=main,multiplier=1.0")
        == 230
    )


def test_the_epoch_can_be_moved():
    module = Realistic("epoch:1000")
    module.now = 1060

    assert module.value("67", "kind=counter,initial=0,rate=100") == 6000


@pytest.mark.parametrize(
    "options",
    [
        "speed:2",
        "period:fast",
        "period:0",
        "period:nan",
        "period:inf",
        "epoch:yesterday",
        "epoch:nan",
        "static:maybe",
    ],
)
def test_options_that_make_no_sense_are_reported(options):
    with pytest.raises(error.SnmpsimError, match="realistic"):
        Realistic(options)


@pytest.mark.parametrize("options", ["epoch:x,static:1", "static:1,period:fast"])
def test_options_are_applied_all_or_none(options):
    module = Realistic()

    # the responder logs what init raises, and goes on to serve
    with pytest.raises(error.SnmpsimError):
        module.ctx["init"](mode="variating", options=options)

    with pytest.raises(error.SnmpsimError, match="options"):
        module.at(100).value("67", "kind=counter,initial=0,rate=100")


@pytest.mark.parametrize(
    "options, static",
    [
        ("static", True),
        ("static:1", True),
        ("static:True", True),
        ("static:0", False),
        ("static:false", False),
        ("static:OFF", False),
        ("period:600", False),
        ("", False),
    ],
)
def test_static_is_a_switch(options, static):
    value = Realistic(options).at(60).value("67", "kind=counter,initial=0,rate=100")

    assert value == (0 if static else 6000)


@pytest.mark.parametrize(
    "tag, record",
    [
        ("2", "kind=tide,base=1"),
        ("2", "base=1"),
        ("2", "kind=wave,amplitude=1"),
        ("2", "kind=wave,base=warm"),
        ("2", "kind=wave,base=1,multiplier=0"),
        ("2", "kind=pdu,quantity=smell,index=1"),
        ("2", "kind=ups,quantity=voltage,index=4"),
        ("2", "kind=ups,quantity=voltage,index=1,side=left"),
        ("65", "kind=counter,rate=-1"),
        ("65", "kind=counter,initial=-5"),
        ("65", "kind=counter,intial=5,rate=1"),
        ("65", "kind=counter,rate=1,period=60"),
        ("65", "kind=counter,rate=nan"),
        ("65", "kind=counter,rate=inf"),
        ("65", "kind=counter,rate=1,phase=nan"),
        ("2", "kind=wave,base=inf"),
        ("2", "kind=wave,base=1,ammplitude=3"),
        ("2", "kind=wave,base=1,multiplier=nan"),
        ("2", "kind=wave,base=1,period=0"),
        ("2", "kind=pdu,quantity=current,value=nan"),
        ("2", "kind=pdu,quantity=voltage,side=main"),
        ("65", "kind=counter,bits=48"),
        ("4", "kind=wave,base=1"),
    ],
)
def test_records_that_make_no_sense_are_reported(tag, record):
    with pytest.raises(error.SnmpsimError, match="realistic"):
        Realistic().value(tag, record)


def pdu(module, quantity, index, value):
    return module.value(
        "2", "kind=pdu,quantity=%s,index=%d,value=%d" % (quantity, index, value)
    )


def test_pdu_values_swing_around_what_was_recorded():
    module = Realistic()

    currents = [
        pdu(module.at(second), "current", 4, 722) for second in range(0, DAY, 300)
    ]

    assert min(currents) < 722 < max(currents)
    assert min(currents) >= 722 * 0.94
    assert max(currents) <= 722 * 1.06


def test_pdu_outlet_without_load_stays_without_it():
    module = Realistic()

    for second in range(0, DAY, 3600):
        for quantity in "current", "power", "apower", "crestfactor":
            assert pdu(module.at(second), quantity, 1, 0) == 0


def test_pdu_input_stays_the_sum_of_its_outlets():
    module = Realistic()

    for second in range(0, DAY, 1800):
        module.at(second)

        outlets = pdu(module, "current", 4, 722000) + pdu(module, "current", 8, 684000)

        assert pdu(module, "current", 0, 1406000) == pytest.approx(outlets, abs=2)


def test_pdu_apparent_power_follows_current_and_voltage():
    module = Realistic()

    for second in range(0, DAY, 1800):
        module.at(second)

        volts = pdu(module, "voltage", 0, 235409) / 1000
        amperes = pdu(module, "current", 0, 1429000) / 1e6
        apparent = pdu(module, "apower", 0, 336400)

        assert apparent / 1000 == pytest.approx(volts * amperes, rel=1e-4)

        # reactive power keeps its sign, power factor and crest factor stay
        assert pdu(module, "rpower", 0, -151000) < 0
        assert pdu(module, "powerfactor", 0, 866) == 866
        assert pdu(module, "crestfactor", 4, 1732) == 1732


def test_pdu_nothing_is_known_of_has_mains_and_no_load():
    module = Realistic("static:1")

    def model(quantity, multiplier):
        return module.value(
            "2", "kind=pdu,quantity=%s,index=0,multiplier=%s" % (quantity, multiplier)
        )

    assert model("voltage", 0.001) == 230000
    assert model("frequency", 0.1) == 500
    assert model("current", 0.001) == 0
    assert model("power", 1.0) == 0


def ups(module, quantity, index, side=None, multiplier=0.001, line=False):
    record = "kind=ups,quantity=%s,index=%d,multiplier=%s" % (
        quantity,
        index,
        multiplier,
    )

    if side:
        record += ",side=" + side

    if line:
        record += ",line_voltage=1"

    return module.value("2", record) * multiplier


@pytest.mark.parametrize("elapsed", [0, 5000, 30000, 70000])
@pytest.mark.parametrize("side", ["main", "bypass", "output"])
def test_ups_phase_is_consistent(side, elapsed):
    module = Realistic().at(elapsed)

    for phase in 1, 2, 3:
        volts = ups(module, "voltage", phase, side)
        amperes = ups(module, "current", phase, side)
        apparent = ups(module, "apower", phase, side)
        power = ups(module, "power", phase, side)
        factor = ups(module, "powerfactor", phase, side)

        assert 220 < volts < 240
        assert apparent == pytest.approx(volts * amperes, rel=1e-3)
        assert power == pytest.approx(apparent * factor, rel=2e-3)

        # between two phases: the square root of three times as much
        assert ups(module, "voltage", phase, side, line=True) == pytest.approx(
            volts * math.sqrt(3), rel=1e-4
        )


def test_ups_takes_more_than_it_gives_and_the_bypass_is_as_the_mains():
    module = Realistic().at(40000)

    for phase in 1, 2, 3:
        assert ups(module, "power", phase, "main") > ups(
            module, "power", phase, "output"
        )

        for quantity in "voltage", "current", "power", "apower", "powerfactor":
            assert ups(module, quantity, phase, "bypass") == ups(
                module, quantity, phase, "main"
            )


def test_ups_total_is_the_sum_of_its_phases_at_a_third_of_200_kva():
    module = Realistic().at(40000)

    total = ups(module, "apower", 0)

    assert total == pytest.approx(
        sum(ups(module, "apower", phase, "output") for phase in (1, 2, 3)), abs=0.01
    )
    assert 60000 < total < 72000

    # 46 kW of it is power
    static = Realistic("static:1")
    assert ups(static, "apower", 0) == pytest.approx(66000)
    assert sum(
        ups(static, "power", phase, "output") for phase in (1, 2, 3)
    ) == pytest.approx(46200)


def test_ups_frequency_is_about_fifty():
    module = Realistic()

    values = {
        ups(module.at(second), "frequency", 0, multiplier=0.1)
        for second in range(0, DAY, 600)
    }

    assert min(values) >= 49.9
    assert max(values) <= 50.1


def test_values_stay_in_their_type():
    module = Realistic().at(1000)

    assert module.value("66", "kind=wave,base=-5,multiplier=1.0") == 0
    assert module.value("2", "kind=wave,base=1e12,multiplier=1.0") == 2**31 - 1
    assert module.value("2", "kind=wave,base=-1e12,multiplier=1.0") == -(2**31)
    assert module.value("2", "kind=wave,base=1e300,multiplier=1e-300") == 2**31 - 1
    assert module.value("66", "kind=pdu,quantity=power,value=5000000000") == 2**32 - 1

    # years on, at the rate of a busy 25 Gbit/s port
    module.at(20 * 365 * DAY)

    for tag, most in ("65", 2**32), ("67", 2**32), ("70", 2**64):
        value = module.value(tag, "kind=counter,initial=1e19,rate=3e9,phase=1")

        assert 0 <= value < most


def test_spaces_around_a_parameter_do_not_hide_it():
    value = Realistic().at(10).value("65", "kind=counter, rate=5 ,initial = 1")

    assert value == 51


def test_a_half_is_rounded_up():
    module = Realistic("static:1")

    assert module.value("2", "kind=wave,base=2.5") == 3
    assert module.value("2", "kind=wave,base=3.5") == 4
    assert module.value("2", "kind=wave,base=-2.5") == -2


def test_ups_output_is_held_steadier_than_the_mains():
    module = Realistic()

    def spread(side):
        record = "kind=ups,quantity=voltage,index=1,side=%s,value=23000" % side
        values = [module.at(second).value("2", record) for second in range(0, DAY, 300)]

        return max(values) - min(values)

    assert spread("output") < spread("main") / 3
    assert spread("bypass") == spread("main")


def test_a_request_that_is_not_for_the_record_is_left_alone():
    module = Realistic().at(1000)
    record = "kind=counter,initial=5"

    # a GET of something under the record, and a SET
    assert module.value("65", record, exactMatch=False, errorStatus="none") == "none"
    assert module.value("65", record, setFlag=True, errorStatus="read-only") == (
        "read-only"
    )


@pytest.fixture(scope="module")
def responder(responder_process):
    with responder_process(
        "--data-dir=%s" % os.path.join(BASE_DIR, "data", "realistic"),
        "--variation-module-options=realistic:static:1",
        port=PORT_NUMBER,
        oid=OID,
    ):
        yield


async def request(command, *oids, options=()):
    snmp_engine = SnmpEngine()
    try:
        error_indication, error_status, _, var_binds = await command(
            snmp_engine,
            CommunityData("public", mpModel=1),
            await UdpTransportTarget.create(
                ("127.0.0.1", PORT_NUMBER), timeout=2, retries=0
            ),
            ContextData(),
            *options,
            *[ObjectType(ObjectIdentity(oid)) for oid in oids],
        )

    finally:
        if snmp_engine.transport_dispatcher:
            snmp_engine.transport_dispatcher.close_dispatcher()

    assert error_indication is None
    assert int(error_status) == 0

    return [
        (str(oid), type(value).__name__, value.prettyPrint())
        for oid, value in var_binds
    ]


PREFIX = "1.3.6.1.4.1.99999.7."

SERVED = [
    (PREFIX + "1.0", "TimeTicks", "1000"),
    (PREFIX + "2.1", "Counter32", str(4545188584124 % 2**32)),
    (PREFIX + "2.2", "Counter64", "4545188584124"),
    (PREFIX + "3.1", "Integer", "337"),
    (PREFIX + "3.2", "Gauge32", "100"),
    (PREFIX + "4.1", "Integer", "235409"),
    (PREFIX + "4.2", "Integer", "0"),
    (PREFIX + "5.1", "Integer", "398"),
]


@pytest.mark.asyncio
async def test_responder_serves_each_type_on_get(responder):
    assert await request(get_cmd, *[oid for oid, _, _ in SERVED]) == SERVED


@pytest.mark.asyncio
async def test_responder_serves_them_on_getnext(responder):
    assert await request(next_cmd, PREFIX + "2.1") == [SERVED[2]]


@pytest.mark.asyncio
async def test_responder_serves_them_on_getbulk(responder):
    answer = await request(bulk_cmd, PREFIX + "1", options=(0, len(SERVED)))

    assert answer == SERVED


@pytest.mark.asyncio
async def test_responder_steps_over_a_record_it_cannot_read(responder):
    # kind=tide: logged, and served as a record that is not there
    answer = await request(next_cmd, PREFIX + "5.1")

    assert answer == [(PREFIX + "7.0", "OctetString", "last")]

    answer = await request(get_cmd, PREFIX + "6.1")

    assert answer == [
        (
            PREFIX + "6.1",
            "NoSuchInstance",
            "No Such Instance currently exists at this OID",
        )
    ]
