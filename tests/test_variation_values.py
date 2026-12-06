#
# What the responder makes of the answers of variation modules
#
import os
import re

import pytest
from pysnmp.proto import rfc1902

import snmpsim
from snmpsim import error
from snmpsim import variation

PACKAGE = os.path.dirname(snmpsim.__file__)
OID = "1.3.6.1.4.1.99999.1.0"

# laLoad of UCD-SNMP-MIB, a DisplayString
LOADS = ["1.3.6.1.4.1.2021.10.1.3.%d" % index for index in (1, 2, 3)]

RECORD = variation.SnmprecRecord()


@pytest.fixture(scope="module")
def modules():
    return variation.load_variation_modules([os.path.join(PACKAGE, "variation")], {})


@pytest.fixture
def serve(modules, request):
    """Answer a GET of a record the way the responder does"""

    def get(line):
        return RECORD.evaluate(
            line.encode("iso-8859-1"),
            variationModules=modules,
            # the state of a record is kept by data file and OID
            dataFile="%s %s" % (request.node.name, line),
            nextFlag=False,
            exactMatch=True,
            setFlag=False,
            origOid=OID,
            origValue=None,
            errorStatus=None,
            varsTotal=1,
            varsRemaining=0,
        )[1]

    return get


def check(modules, line):
    """What lint finds in a record"""
    oid, tag, value = RECORD.grammar.parse(line.encode("iso-8859-1"))
    tag, _, module = tag.partition(":")

    return modules[module][0]["check"](oid, tag, value)


# the parameters a module needs to answer a GET at once, sending nothing
QUIET = {"delay": "wait=0", "error": "op=set", "notification": "version=2c,host=h"}


@pytest.mark.parametrize("module", sorted(QUIET))
@pytest.mark.parametrize(
    "tag, hexvalue, octets",
    [
        ("4", "414243", b"ABC"),
        ("4x", "414243", b"ABC"),
        ("4x", "00127962F940", b"\x00\x12\x79\x62\xf9\x40"),
        ("4e", "5c78005c", b"\\x\x00\\"),
        ("64", "c0000219", b"\xc0\x00\x02\x19"),
        ("64x", "c0000219", b"\xc0\x00\x02\x19"),
        ("68x", "9f780442c80000", b"\x9f\x78\x04\x42\xc8\x00\x00"),
        # an odd digit at the end is an octet of its own, whatever the flag
        ("4", "41a", b"A\x0a"),
        ("4x", "41a", b"A\x0a"),
    ],
)
def test_a_hexvalue_is_the_octets_of_the_value(
    modules, serve, module, tag, hexvalue, octets
):
    line = "%s|%s:%s|hexvalue=%s,%s" % (OID, tag, module, hexvalue, QUIET[module])

    assert check(modules, line) == []
    assert serve(line).asOctets() == octets


@pytest.mark.parametrize("module", sorted(QUIET))
def test_a_value_of_a_hex_type_is_still_hex_digits(modules, serve, module):
    line = "%s|4x:%s|value=414243,%s" % (OID, module, QUIET[module])

    assert check(modules, line) == []
    assert serve(line).asOctets() == b"ABC"


@pytest.mark.parametrize("module", sorted(QUIET))
def test_a_hexvalue_that_does_not_fit_the_type_is_reported(modules, serve, module):
    # an IpAddress is four octets
    line = "%s|64x:%s|hexvalue=0a0b0c,%s" % (OID, module, QUIET[module])

    [(severity, message)] = check(modules, line)

    assert severity == "ERROR"
    assert 'hexvalue "0a0b0c" cannot be served as type 64x' in message

    with pytest.raises(error.SnmpsimError):
        serve(line)


@pytest.mark.parametrize("module", sorted(QUIET))
@pytest.mark.parametrize("tag", ["4", "4x", "4e"])
@pytest.mark.parametrize("hexvalue", ["4g", "-1", "41-1"])
def test_a_hexvalue_that_is_not_hex_is_reported(modules, serve, module, tag, hexvalue):
    line = "%s|%s:%s|hexvalue=%s,%s" % (OID, tag, module, hexvalue, QUIET[module])

    assert [severity for severity, _ in check(modules, line)] == ["ERROR"]

    with pytest.raises((error.SnmpsimError, ValueError)):
        serve(line)


@pytest.mark.parametrize(
    "value",
    [
        rfc1902.OctetString("plain"),
        rfc1902.OctetString("one, two"),
        rfc1902.OctetString(hexValue="008d120f4fa4"),
        rfc1902.OctetString(hexValue="000000000000"),
        rfc1902.OctetString(""),
        rfc1902.IpAddress("192.0.2.25"),
        rfc1902.Opaque(hexValue="9f780442c80000"),
    ],
)
def test_what_delay_records_is_served(modules, serve, value):
    recorded = RECORD.format(
        rfc1902.ObjectName(OID),
        value,
        variationModule=modules["delay"][0],
        stopFlag=False,
        origValue=value,
        # later than now: the delay is cut to nothing
        reqTime=2**33,
    ).decode("iso-8859-1")

    assert ":delay|" in recorded
    assert check(modules, recorded) == []

    served = serve(recorded)

    assert served.tagSet == value.tagSet
    assert served.asOctets() == value.asOctets()


# numeric


def test_numeric_serves_a_string_as_snmpd_serves_a_load_average(serve):
    line = "%s|4:numeric|rate=0,initial=%s"

    assert serve(line % (OID, "12.3456")).asOctets() == b"12.35"
    assert serve(line % (OID, "3")).asOctets() == b"3.00"
    assert serve(line % (OID, "0.0000329")).asOctets() == b"0.00"


@pytest.mark.parametrize("tag", ["2", "65", "66", "67", "70"])
def test_numeric_drops_the_fraction_of_a_number(serve, tag):
    assert int(serve("%s|%s:numeric|rate=0,initial=12.9" % (OID, tag))) == 12


def test_numeric_adds_to_the_number_behind_a_string(serve):
    # `cumulative` goes on from the number, not from the text served
    line = "%s|4:numeric|scale=0,offset=1,cumulative=1,initial=0.004" % OID

    first, second = serve(line), serve(line)

    assert float(second) >= float(first)


@pytest.mark.parametrize("tag", ["4x", "4e", "6", "64", "68"])
def test_numeric_fails_and_reports_the_types_it_does_not_serve(modules, serve, tag):
    # the value is below the default `min`, a whole number, and is served as
    # it: an Opaque made of one is that many zero octets
    line = "%s|%s:numeric|rate=0,initial=-1" % (OID, tag)

    assert [severity for severity, _ in check(modules, line)] == ["ERROR"]

    with pytest.raises(error.SnmpsimError, match="does not hold the numbers"):
        serve(line)


def test_the_bundled_load_averages_are_served(modules, serve):
    with open(os.path.join(PACKAGE, "data", "public.snmprec")) as fl:
        records = [line for line in fl if line.split("|")[0] in LOADS]

    assert len(records) == len(LOADS)

    for line in records:
        assert check(modules, line) == []
        assert re.match(r"^\d+\.\d\d$", serve(line).asOctets().decode())
