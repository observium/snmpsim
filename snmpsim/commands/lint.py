#
# This file is part of snmpsim software.
#
# Copyright (c) 2010-2019, Ilya Etingof <etingof@gmail.com>
# License: https://www.pysnmp.com/snmpsim/license.html
#
# SNMP simulation data validation tool
#
import argparse
import math
import os
import sys

from pyasn1.codec.ber import decoder
from pyasn1.codec.ber import encoder
from pyasn1.type import univ
from pysnmp.proto import rfc1902

from snmpsim import confdir
from snmpsim import utils
from snmpsim.grammar import unconstrained
from snmpsim.grammar.snmprec import SnmprecGrammar
from snmpsim.record import dump
from snmpsim.record import mvc
from snmpsim.record import sap
from snmpsim.record import snmprec
from snmpsim.record import walk
from snmpsim.record.search.file import get_record
from snmpsim.variation_check import ERROR
from snmpsim.variation_check import WARNING

# data file types and parsers
RECORD_TYPES = {
    dump.DumpRecord.ext: dump.DumpRecord(),
    mvc.MvcRecord.ext: mvc.MvcRecord(),
    sap.SapRecord.ext: sap.SapRecord(),
    walk.WalkRecord.ext: walk.WalkRecord(),
    snmprec.SnmprecRecord.ext: snmprec.SnmprecRecord(),
    snmprec.CompressedSnmprecRecord.ext: snmprec.CompressedSnmprecRecord(),
}

DESCRIPTION = (
    "SNMP simulation data validation tool. Reports every record whose value "
    "cannot be served to SNMP clients, along with the records the simulator "
    "has to repair before serving them. Online documentation at "
    "https://observium.github.io/snmpsim-ng/"
)


def get_record_type(path):
    """Return record parser suitable for the given file, `None` if unknown"""
    for ext in sorted(RECORD_TYPES, key=len, reverse=True):
        if path.endswith(os.path.extsep + ext):
            return RECORD_TYPES[ext]


def opaque_real(octets):
    """The number of a BER REAL making up the whole of an Opaque, else `None`

    net-snmp wraps a float in an Opaque as its own tag, 9f 78, and four
    octets of IEEE 754. snmpsim's walk conversion before 2026.11.1 wrote a
    BER REAL instead, which net-snmp shows as bare octets, and made it of the
    walk text with the "Float: " prefix cut off twice: 0 of 0.900000.
    """
    if octets[:1] != b"\x09":
        return None

    try:
        real, rest = decoder.decode(octets, asn1Spec=univ.Real())

    except Exception:
        return None

    if rest:
        return None

    # X.690 8.5.9 special values, two of which pyasn1 decodes as infinities
    special = {b"\x40": "inf", b"\x41": "-inf", b"\x42": "nan", b"\x43": "-0"}

    length = octets[1]
    contents = octets[2 + (length & 0x7F if length & 0x80 else 0) :]

    if contents in special:
        return special[contents]

    try:
        number = float(real)

    except (OverflowError, ValueError):
        number = math.inf

    if math.isinf(number):
        # an infinity not told as one, a decimal REAL beyond a float among them
        return "too large for a float"

    return "%.15g" % number


class VariationModules:
    """The variation modules a record may name, loaded to check records

    They are found where the responder finds them, and loaded as it loads
    them, but not initialised: a module's `check` runs on its own, with no
    file, connection or program of the module's open.
    """

    def __init__(self, search_path):
        # the directories there are, to tell where a module was looked for
        self.found = [path for path in search_path if os.path.isdir(path)]
        self.paths = {}

        for directory in self.found:
            try:
                file_names = sorted(os.listdir(directory))

            except OSError:
                continue

            for file_name in file_names:
                name, ext = os.path.splitext(file_name)

                # the first one found is the one the responder loads
                if ext == ".py" and name not in self.paths:
                    self.paths[name] = os.path.join(directory, file_name)

        # name: the module's check, or None, or why it could not be loaded
        self.checks = {}

    def check(self, name, oid, tag, value):
        """The problems of a record of the module `name`"""
        if name not in self.paths:
            return [
                (
                    WARNING,
                    'no variation module "%s" in %s: the responder fails to '
                    "answer this record unless one is loaded under that name"
                    % (name, os.pathsep.join(self.found) or "no directory"),
                )
            ]

        if name not in self.checks:
            self.checks[name] = check = self.load(name)

            # told once, at the first of its records
            if isinstance(check, str):
                return [
                    (
                        WARNING,
                        'variation module "%s" could not be loaded here, its '
                        "records are not checked: %s" % (name, check),
                    )
                ]

        check = self.checks[name]

        if not callable(check):
            return []

        try:
            problems = list(check(oid, tag, value))

            for severity, message in problems:
                if severity not in (ERROR, WARNING):
                    raise ValueError('unknown severity "%s"' % severity)

        except (Exception, SystemExit) as exc:
            return [(ERROR, "%s: the check of the record failed: %s" % (name, exc))]

        return problems

    def load(self, name):
        path = self.paths[name]

        # the context the responder executes a module in
        ctx = {"path": path, "alias": name, "args": "", "moduleContext": {}}

        try:
            with open(path) as fl:
                exec(compile(fl.read(), path, "exec"), ctx)

        except (Exception, SystemExit) as exc:
            return "%s" % (exc or exc.__class__.__name__)

        return ctx.get("check")


def check_variation_record(modules, oid, tag, value):
    """Check a record whose value a variation module makes"""
    tag, name = tag.split(":", 1)

    type_tag, _ = snmprec.SnmprecRecord.unpack_tag(tag)

    # no type at all is for the modules that serve values typed elsewhere,
    # multiplex and sql
    if type_tag and type_tag not in SnmprecGrammar.TAG_MAP:
        return [(ERROR, 'unknown type "%s"' % tag)]

    return modules.check(name, oid, tag, value)


def check_record(parser, line, modules=None):
    """Check a single record, return a list of (severity, message) tuples"""
    try:
        oid, tag, value = parser.grammar.parse(line)

    except Exception as exc:
        return [(ERROR, "broken record: %s" % exc)]

    if ":" in tag:
        if not isinstance(parser, snmprec.SnmprecRecord):
            return []

        # a colon with no module after it is a plain record to the responder
        if tag.endswith(":"):
            tag = tag[:-1]

        # the value is made at run time, the module tells what it needs
        elif modules is None:
            return []

        else:
            return check_variation_record(modules, oid, tag, value)

    try:
        oid = parser.evaluate_oid(oid)

    except Exception as exc:
        return [(ERROR, "broken OID: %s" % exc)]

    try:
        _, _, val = parser.evaluate_value(oid, tag, value)

    except Exception as exc:
        return [(ERROR, "%s" % exc)]

    try:
        encoder.encode(val)

    except Exception as exc:
        return [(ERROR, "value %r can not be encoded: %s" % (value, exc))]

    limits = unconstrained.out_of_range(val)

    if limits:
        return [
            (
                WARNING,
                "value %s is outside the %s range %d..%d, served as recorded"
                % (val.prettyPrint(), val.__class__.__name__, limits[0], limits[1]),
            )
        ]

    if isinstance(val, rfc1902.Opaque):
        number = opaque_real(val.asOctets())

        if number is not None:
            return [
                (
                    WARNING,
                    "Opaque holds a BER REAL, %s, which net-snmp does not read "
                    "as an Opaque Float, served as recorded" % number,
                )
            ]

    if isinstance(val, univ.ObjectIdentifier):
        served = val.prettyPrint()

        if value.strip().strip(".") != served:
            return [
                (
                    WARNING,
                    "short OID value %r is served as %s" % (value.strip(), served),
                )
            ]

    return []


def check_file(path, parser, quiet=False, modules=None):
    """Check a single data file, return (errors, warnings, records) counts"""
    errors = warnings = records = 0

    try:
        text = parser.open(path)

    except OSError as exc:
        sys.stdout.write("%s: %s: %s\r\n" % (path, ERROR, exc))
        return 1, 0, 0

    try:
        line_no = 0
        offset = 0

        while True:
            line, line_no, offset = get_record(text, line_no, offset)

            if not line:
                break

            offset += len(line)
            records += 1

            for severity, message in check_record(parser, line, modules):
                if severity == ERROR:
                    errors += 1

                else:
                    warnings += 1

                if not quiet or severity == ERROR:
                    sys.stdout.write(
                        "%s:%d: %s: %s\r\n" % (path, line_no, severity, message)
                    )

    finally:
        text.close()

    return errors, warnings, records


def get_files(paths):
    """Expand the given paths into a sorted list of (path, parser) tuples"""
    files = []

    for path in paths:
        if os.path.isdir(path):
            for dir_name, _, file_names in os.walk(path):
                for file_name in file_names:
                    full_path = os.path.join(dir_name, file_name)
                    parser = get_record_type(full_path)

                    if parser:
                        files.append((full_path, parser))

        else:
            parser = get_record_type(path)

            if not parser:
                parser = RECORD_TYPES[snmprec.SnmprecRecord.ext]

            files.append((path, parser))

    return sorted(files)


def main():
    parser = argparse.ArgumentParser(description=DESCRIPTION)

    parser.add_argument("-v", "--version", action="version", version=utils.TITLE)

    parser.add_argument(
        "--quiet", action="store_true", help="Report errors, but not warnings"
    )

    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings (such as repaired values) as errors",
    )

    parser.add_argument(
        "--variation-modules-dir",
        metavar="<DIR>",
        type=str,
        action="append",
        default=[],
        help="Variation modules search path(s), as the responder takes them: "
        "they replace the built-in search path",
    )

    parser.add_argument(
        "paths",
        metavar="<FILE|DIR>",
        nargs="*",
        default=["."],
        help="Simulation data files or directories to check (default: .)",
    )

    args = parser.parse_args()

    files = get_files(args.paths)

    if not files:
        sys.stderr.write("No simulation data files found\r\n")
        return 1

    modules = VariationModules(
        [os.path.abspath(path) for path in args.variation_modules_dir]
        or confdir.variation
    )

    errors = warnings = records = 0

    for path, record_type in files:
        file_errors, file_warnings, file_records = check_file(
            path, record_type, quiet=args.quiet, modules=modules
        )

        errors += file_errors
        warnings += file_warnings
        records += file_records

    if not args.quiet:
        sys.stdout.write(
            "# Checked %d record(s) in %d file(s): %d error(s), "
            "%d warning(s)\r\n" % (records, len(files), errors, warnings)
        )

    if errors or args.strict and warnings:
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
