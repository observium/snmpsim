import pytest

from pysnmp.proto import rfc1902

from snmpsim.error import SnmpsimError
from snmpsim.grammar.snmprec import SnmprecGrammar
from snmpsim.record.dump import DumpRecord
from snmpsim.record.snmprec import SnmprecRecord


def test_escaped_value_preserves_trailing_space():
    record = SnmprecRecord()

    oid, value = record.evaluate(
        b"1.3.6.1.2.1.3.1.1.3.3.1.85.209.202.32|64e|U\\xd1\\xca \n"
    )

    assert oid.prettyPrint() == "1.3.6.1.2.1.3.1.1.3.3.1.85.209.202.32"
    assert list(value) == [85, 209, 202, 32]


SYSNAME = "1.3.6.1.2.1.1.5.0"


# A space after an escaped value, or after a string written out as it is,
# is an octet of the value. After hex digits or an address it is not: a hex
# string ending in one came out with a zero octet added, and a hex IpAddress
# with one could not be read at all.
@pytest.mark.parametrize(
    "tag, text, octets",
    [
        ("4x", "414243 ", b"ABC"),
        ("4x", "414243\t \r", b"ABC"),
        ("68x", "414243 ", b"ABC"),
        ("64x", "0a000001 ", b"\x0a\x00\x00\x01"),
        ("64", "10.0.0.1 ", b"\x0a\x00\x00\x01"),
        ("4", "abc ", b"abc "),
        ("68", "abc  ", b"abc  "),
        ("4e", "abc ", b"abc "),
        ("4e", "abc\\x20 ", b"abc  "),
    ],
)
def test_space_after_a_value_is_kept_only_where_it_is_an_octet(tag, text, octets):
    oid, value = SnmprecRecord().evaluate(f"{SYSNAME}|{tag}|{text}\n".encode())

    assert value.asOctets() == octets


@pytest.mark.parametrize("octets", [b"Cisco IOS  ", b"tab\t ", b"a\\b "])
def test_escaped_strings_output_is_read_back_as_written(octets):
    """What `--escaped-strings` writes keeps the spaces a string ends in."""
    record = SnmprecRecord()

    line = record.format(SYSNAME, rfc1902.OctetString(octets), nohex=True)
    _, value = record.evaluate(line)

    assert value.asOctets() == octets


# a tag with a variation module after the colon: the type before it decides
@pytest.mark.parametrize(
    "tag, value",
    [
        ("4e:writecache", "value=abc "),
        ("4:writecache", "value=abc "),
        ("64x:writecache", "value=0a000001"),
        ("2:numeric", "min=1"),
        (":multiplex", "dir=snapshots"),
    ],
)
def test_space_after_a_variation_module_value(tag, value):
    _, parsed_tag, parsed = SnmprecGrammar().parse(
        f"{SYSNAME}|{tag}|{value} \n".encode()
    )

    assert parsed_tag == tag
    assert parsed == (value + " " if tag.split(":")[0] in ("4e", "4") else value)


@pytest.mark.parametrize(
    "tag, text, expected",
    [("2", "5 ", 5), ("65", "7 \r", 7), ("6", "1.3.6 ", (1, 3, 6))],
)
def test_space_after_a_number_or_an_oid_is_not_part_of_it(tag, text, expected):
    oid, value = SnmprecRecord().evaluate(f"{SYSNAME}|{tag}|{text}\n".encode())

    assert value == expected


def test_space_after_a_null_is_not_part_of_it():
    oid, value = SnmprecRecord().evaluate(f"{SYSNAME}|5| \n".encode())

    assert value.isValue


@pytest.mark.parametrize("tag", ["4", "4x", "4e", "68", "68x"])
def test_empty_value_of_a_string_type_is_zero_octets(tag):
    oid, value = SnmprecRecord().evaluate(f"{SYSNAME}|{tag}|\n".encode())

    assert oid.prettyPrint() == SYSNAME
    assert value.isValue
    assert value.asOctets() == b""


# an empty hex value used to come out as an object with no value at all:
# nothing complained until the answer had to be encoded
@pytest.mark.parametrize(
    "tag",
    ["2", "2x", "2e", "6", "6x", "64", "64x", "65", "65x", "66", "66x"]
    + ["67", "67x", "70", "70x"],
)
def test_empty_value_of_a_type_that_has_none_is_a_broken_record(tag):
    with pytest.raises(SnmpsimError):
        SnmprecRecord().evaluate(f"{SYSNAME}|{tag}|\n".encode())


@pytest.mark.parametrize("text", ["", '""', " ", "\r"])
def test_empty_string_in_a_dump_is_zero_octets(text):
    oid, value = DumpRecord().evaluate(f"{SYSNAME}|6|{text}\n".encode())

    assert oid.prettyPrint() == SYSNAME
    assert value.asOctets() == b""


def test_lone_quote_in_a_dump_is_kept():
    oid, value = DumpRecord().evaluate(f'{SYSNAME}|6|"\n'.encode())

    assert value.asOctets() == b'"'


@pytest.mark.parametrize("tag", ["0", "1", "2", "3", "5", "7", "8", "9"])
def test_empty_value_in_a_dump_is_a_broken_record_where_the_type_has_none(tag):
    with pytest.raises(SnmpsimError):
        DumpRecord().evaluate(f"{SYSNAME}|{tag}|\n".encode())
