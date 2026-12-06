"""An OID value whose first two arcs BER cannot carry is a broken record.

BER puts the first two arcs of an OID into one sub-identifier, `40 * X + Y`,
which only works for X of 0, 1 or 2 and, under 0 and 1, for Y below 40. pyasn1
builds `7.0` or `1.40` without a word and only fails when the response is
encoded, so a recording holding one used to make the responder drop the whole
response: a GET of it, and every walk across it, timed out. No device can
have sent such a value, and there is nothing to repair it into, so it is
answered as any other value that cannot be encoded: noSuchInstance on a GET,
stepped over on GETNEXT and GETBULK. `2.999` is a fine OID and is served.
"""
import pytest
import snmp_messages
from pyasn1.codec.ber import encoder
from pysnmp.proto import rfc1902
from snmp_messages import V1
from snmp_messages import V2C
from snmp_messages import V3
from snmp_messages import answer
from snmp_messages import ask
from snmp_messages import engine_id

from snmpsim.error import SnmpsimError
from snmpsim.record.snmprec import SnmprecRecord

PORT = 1707

# a USM user without keys: noAuthNoPriv
V3_USER = "arcs"

COMMUNITY = "arcs"

BASE = "1.3.6.1.4.1.99999.51"

# OID values BER has no encoding for; `7` comes out as `7.0` once the
# missing second arc is restored, and that cannot be encoded either
IMPOSSIBLE = ["7.0", "3.1", "1.40", "0.40", "0.4294967295", "7"]

# the first two arcs at the edges of what BER carries
POSSIBLE = ["0.39", "1.39", "2.40", "2.999"]

RECORDS = (
    [("4", "before")]
    + [("6", value) for value in IMPOSSIBLE]
    + [("6", value) for value in POSSIBLE]
    + [("4", "after")]
)

OIDS = [f"{BASE}.{n}.0" for n in range(1, len(RECORDS) + 1)]

BROKEN = [oid for oid, (tag, value) in zip(OIDS, RECORDS) if value in IMPOSSIBLE]

SERVED = [oid for oid in OIDS if oid not in BROKEN]

NO_SUCH_INSTANCE = b"\x81\x00"


@pytest.mark.parametrize("value", IMPOSSIBLE)
def test_oid_value_ber_cannot_carry_is_rejected(value):
    with pytest.raises(SnmpsimError):
        SnmprecRecord().evaluate(f"{BASE}.1.0|6|{value}\n".encode())


@pytest.mark.parametrize("value", POSSIBLE)
def test_oid_value_at_the_edge_of_ber_is_kept(value):
    _, served = SnmprecRecord().evaluate(f"{BASE}.1.0|6|{value}\n".encode())

    assert str(served) == value
    encoder.encode(served)


@pytest.fixture(scope="module")
def responder(tmp_path_factory, responder_process):
    data = tmp_path_factory.mktemp("data")
    (data / f"{COMMUNITY}.snmprec").write_text(
        "".join(f"{oid}|{tag}|{value}\n" for oid, (tag, value) in zip(OIDS, RECORDS))
    )

    with responder_process(
        f"--data-dir={data}",
        f"--cache-dir={tmp_path_factory.mktemp('cache')}",
        f"--v3-user={V3_USER}",
        port=PORT,
        oid=OIDS[0],
        community=COMMUNITY,
    ):
        yield engine_id(PORT)


def request(version, engine, pdu_type, oids, repetitions=0):
    if version == V3:
        return snmp_messages.v3_message(
            pdu_type, oids, engine, COMMUNITY, V3_USER, repetitions
        )

    return snmp_messages.message(version, pdu_type, oids, COMMUNITY, repetitions)


VERSIONS = pytest.mark.parametrize("version", [V1, V2C, V3], ids=["v1", "v2c", "v3"])


@VERSIONS
@pytest.mark.parametrize("oid", BROKEN)
def test_get_of_it_is_answered(responder, version, oid):
    response = ask(PORT, request(version, responder, "GetRequestPDU", [oid]))

    assert response is not None, "the response was dropped"

    error_status, error_index, var_binds = answer(response)

    if version == V1:
        # noSuchName, on the only variable asked for
        assert (error_status, error_index) == (2, 1)

    else:
        assert (error_status, error_index) == (0, 0)
        assert var_binds == [(oid, NO_SUCH_INSTANCE)]


@VERSIONS
def test_getnext_steps_over_it(responder, version):
    oid, walked = BASE, []

    while True:
        response = ask(PORT, request(version, responder, "GetNextRequestPDU", [oid]))

        assert response is not None, f"the response after {oid} was dropped"

        error_status, _, var_binds = answer(response)

        if error_status or not var_binds[0][0].startswith(BASE + "."):
            break

        oid, value = var_binds[0]

        # endOfMibView past the last record, on SNMPv2c and v3
        if value[0] in (0x80, 0x81, 0x82):
            break

        walked.append((oid, value))

        assert len(walked) <= len(OIDS)

    assert [oid for oid, _ in walked] == SERVED

    # and what is served is the OID recorded
    for oid, value in walked:
        tag, recorded = RECORDS[OIDS.index(oid)]

        if tag == "6":
            assert value == encoder.encode(rfc1902.ObjectName(recorded))


@pytest.mark.parametrize("version", [V2C, V3], ids=["v2c", "v3"])
def test_getbulk_steps_over_it(responder, version):
    response = ask(
        PORT,
        request(
            version, responder, "GetBulkRequestPDU", [BASE], repetitions=len(SERVED)
        ),
    )

    assert response is not None, "the response was dropped"

    error_status, _, var_binds = answer(response)

    assert error_status == 0
    assert [oid for oid, _ in var_binds] == SERVED
