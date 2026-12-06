#
# This file is part of snmpsim software.
#
# Copyright (c) 2010-2019, Ilya Etingof <etingof@gmail.com>
# License: https://www.pysnmp.com/snmpsim/license.html
#
import re
from string import ascii_letters
from string import digits

from pyasn1.type import univ
from pysnmp.proto import rfc1902, rfc1905

from snmpsim import error
from snmpsim.grammar import unconstrained
from snmpsim.grammar.abstract import AbstractGrammar


class SnmprecGrammar(AbstractGrammar):
    ALNUMS = set(str(ascii_letters + digits).encode("iso-8859-1"))

    TAG_MAP = {}

    # the types whose value may end in a space: any escaped one, and the two
    # string types, OCTET STRING and Opaque, written out as they are
    KEEPS_TRAILING_SPACE = re.compile(r"^(\d+e|4|68)$")

    SNMP_TYPES = (
        unconstrained.Gauge32,
        unconstrained.Integer32,
        rfc1902.IpAddress,
        univ.Null,
        univ.ObjectIdentifier,
        rfc1902.OctetString,
        unconstrained.TimeTicks,
        rfc1902.Opaque,
        unconstrained.Counter32,
        unconstrained.Counter64,
        rfc1905.NoSuchObject,
        rfc1905.NoSuchInstance,
        rfc1905.EndOfMibView,
    )

    for typ in SNMP_TYPES:
        TAG_MAP[str(sum(x for x in typ.tagSet[0]))] = typ

    def build(self, oid, tag, val):
        if oid and tag:
            return f"{oid}|{tag}|{val}\n".encode("iso-8859-1")

        raise error.SnmpsimError(f"empty OID/tag <{oid}/{tag}>")

    def parse(self, line):
        try:
            oid, tag, value = line.decode("iso-8859-1").split("|", 2)

        except Exception as exc:
            raise error.SnmpsimError(f"broken record <{line}>: {exc}")

        else:
            if oid and tag:
                tag = tag.strip()
                value = value.strip("\r\n\t")

                # A trailing space is an octet of an escaped value - the
                # last one of an IpAddress ending in 32 - and of a string
                # written out as it is, which `--escaped-strings` leaves a
                # padded DisplayString as. After hex digits, a number, an
                # address or an OID it is not part of the value, and would
                # make a hex string an octet longer or an IpAddress or a
                # Null unreadable.
                if not self.KEEPS_TRAILING_SPACE.match(tag.partition(":")[0]):
                    value = value.rstrip()

                return oid.strip(), tag, value

            raise error.SnmpsimError("broken record <%s>" % line)

    # helper functions

    def get_tag_by_type(self, value):
        for tag, typ in self.TAG_MAP.items():
            if typ.tagSet[0] == value.tagSet[0]:
                return tag

        raise Exception(f"error: unknown type of {value}")

    def hexify_value(self, value):
        if value.tagSet in (
            univ.OctetString.tagSet,
            rfc1902.Opaque.tagSet,
            rfc1902.IpAddress.tagSet,
        ):
            nval = value.asNumbers()

            for x in nval:
                if value.tagSet == rfc1902.IpAddress.tagSet or x not in self.ALNUMS:
                    return "".join(["%.2x" % x for x in nval])
