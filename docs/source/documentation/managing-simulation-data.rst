
.. _managing-simulation-data:

Simulation data
===============

SNMP agent simulation revolves around the contents of *.snmprec* files.

.. _snmprec:

File format
-----------

The *.snmprec* file format is optimised to be compact, human-readable and
inexpensive to parse. It's also important to store full and exact
response information in a most intact form. Here's an example data
file content:

.. code-block:: bash

    1.3.6.1.2.1.1.1.0|4|Linux 2.6.25.5-smp SMP Tue Jun 19 14:58:11 CDT 2007 i686
    1.3.6.1.2.1.1.2.0|6|1.3.6.1.4.1.8072.3.2.10
    1.3.6.1.2.1.1.3.0|67|233425120
    1.3.6.1.2.1.2.2.1.6.2|4x|00127962f940
    1.3.6.1.2.1.4.22.1.3.2.192.21.54.7|64x|c3dafe61

There is a pipe-separated triplet of *OID|tag|value* items where:

* OID is a dot-separated set of numbers
* Tag is a BER-encoded ASN.1 tag. A modifier can be appended to the
  tag number. The following modifiers are known:

    - *x* when the value is hexified (e.g. '0102')
    - *e* when the value is a Python string literal (e.g. '\x01\x02hello')
    - Colon-separated reference to a variation module

* The value is either a printable string or a hexified string or a raw
  Python string. Unless it's a number.

Valid tag values and their corresponding ASN.1/SNMP types are:

* 2 - Integer32
* 4 - OCTET STRING
* 5 - NULL
* 6 - OBJECT IDENTIFIER
* 64 - IpAddress
* 65 - Counter32
* 66 - Gauge32
* 67 - TimeTicks
* 68 - Opaque
* 70 - Counter64
* 128 - noSuchObject
* 129 - noSuchInstance
* 130 - endOfMibView

The last three have no value (``1.3.6.1.2.1.1.9.0|128|``): they record that
the agent had nothing for the variable. A GET of it is answered with what
is recorded, *noSuchObject* or *noSuchInstance*. An *endOfMibView* is no
answer to a GET (:RFC:`3416#section-4.2.1` leaves it to GETNEXT and
GETBULK), and a GET of one is answered as for a variable the recording does
not hold, with *noSuchInstance*. A GETNEXT or GETBULK steps over
all three to the next variable that has a value, as
:RFC:`3416#section-4.2.2` has it, rather than sending them, which would stop
a manager's walk there. To have an agent send one anyway, use the
:ref:`error variation module <variate-error>` with *status=noSuchObject* and
the like. The :ref:`multiplex <variate-multiplex>` and
:ref:`sql <variate-sql>` modules, which serve a whole subtree from
snapshots and from a table, answer the exceptions these hold in the same
way; the *redis* module still sends them as they are.

A value is everything after the second pipe, up to the end of the line.
Spaces at the end of it belong to the value: a string may end with them,
and so may an *IpAddress* written with the *e* modifier, whose last octet
32 is a space.

An *Opaque* value (tag 68) holds whatever the agent wrapped into it. The
floating point numbers of net-snmp agents are the usual case; they are
kept in hex, the sub-type first: *68x|9f780442c80000* is the float 100.0,
*68x|9f79083ff8000000000000* the double 1.5.

A number is kept as the device sent it even where it does not fit its
type, and an OBJECT IDENTIFIER of a single arc is served as the two arcs
it stands for; :ref:`snmpsim-lint-records <snmpsim-lint-records>` reports
both, along with the values which cannot be served at all.

Besides plain-text form, compressed *.snmprec.bz2* files are also supported.

.. _snmpsim-manage-records:

Managing data files
-------------------

The *snmpsim-manage-records* tool is designed to perform a few handy operations
on the data files.

If you possess *.snmpwalk* or *.sapwalk* snapshots and wish to convert them
into Simulator's native *.snmprec* data file format (what can be required
for using variation modules), run the *snmpsim-manage-records* tool like this:

.. code-block:: bash

    $ snmpsim-manage-records --input-file=linux.snmpwalk \
        --source-record-type=snmpwalk
    1.3.6.1.2.1.1.1.0|4|Linux cray 2.6.37.6-smp #2 SMP Sat Apr 9 23:39:07 CDT 2011 i686
    1.3.6.1.2.1.1.2.0|6|1.3.6.1.4.1.8072.3.2.10
    1.3.6.1.2.1.1.3.0|67|121722922
    1.3.6.1.2.1.1.4.0|4|Root <root@cray> (configure /etc/snmp/snmp.local.conf)
    1.3.6.1.2.1.1.5.0|4|new system name
    1.3.6.1.2.1.1.6.0|4|KK12 (edit /etc/snmp/snmpd.conf)
    1.3.6.1.2.1.1.8.0|67|0
    1.3.6.1.2.1.1.9.1.2.1|6|1.3.6.1.6.3.11.2.3.1.1
    1.3.6.1.2.1.1.9.1.2.2|6|1.3.6.1.6.3.15.2.1.1
    1.3.6.1.2.1.1.9.1.2.3|6|1.3.6.1.6.3.10.3.1.1
    ...
    # Records: written 3711, filtered out 0, deduplicated 0, broken 0, variated 0

What the conversion makes of the values *snmpwalk* wraps onto several
lines, of strings which are not ASCII and of *Opaque* numbers is shown in
:ref:`snmpwalk-dump`.

Records are written as they are read, so the size of a file that can be
converted does not depend on the memory of the machine. Only
*--sort-records* has to hold all the records until the last one is read.

.. _broken-records:

A line which cannot be converted is a broken record. Without
*--ignore-broken-records* the first one stops the conversion: the tool
quotes the line, says what is wrong with it and exits with status 1,
leaving the records ahead of that line in the output. With the option
such lines are reported, skipped and counted in the closing summary. Here
the walk was taken without *-On*, so it has names where the Simulator
needs OIDs:

.. code-block:: bash

    $ snmpsim-manage-records --input-file=named.snmpwalk \
        --source-record-type=snmpwalk
    ERROR: broken record <b'SNMPv2-MIB::sysName.0 = STRING: switch\n'>: OID
    'SNMPv2-MIB::sysName.0' is not in numbers (snmpwalk -On prints them so):
    Malformed Object ID SNMPv2-MIB::sysName.0 at ObjectIdentifier: None
    1.3.6.1.2.1.1.1.0|4|ok
    $ echo $?
    1

The message is printed under *--quiet* as well.

SNMP Simulator requires data files to be sorted (by OID) and containing no
duplicate OIDs. In case your data file does not comply with these requirements
for some reason, you could pass it through the *snmpsim-manage-records* tool to
fix data file:

.. code-block:: bash

    $ snmpsim-manage-records --input-file=tcp-mib.snmprec --sort-records
      --ignore-broken-records --deduplicate-records
    1.3.6.1.2.1.6.1.0|2|1
    1.3.6.1.2.1.6.2.0|2|4
    1.3.6.1.2.1.6.3.0|2|2
    1.3.6.1.2.1.6.4.0|2|4
    ...
    1.3.6.1.2.1.6.20.1.2.2.0.432|4|
    1.3.6.1.2.1.6.20.1.3.2.0.432|66|80
    1.3.6.1.2.1.6.20.1.4.2.0.432|66|1524968792
    # Records: written 33, filtered out 0, deduplicated 0, broken 0, variated 0

If you have a huge data file and wish to use just a part of it for
simulation purposes, snmpsim-manage-records tool could cut a slice form a
data file and store records in a new one:

.. code-block:: bash

    $ snmpsim-manage-records --input-file=tcp-mib.snmprec \
        --start-object=1.3.6.1.2.1.6.13 --stop-object=1.3.6.1.2.1.6.14
    1.3.6.1.2.1.6.13.1.1.72.192.51.208.2.234.233.215.7.3|2|1
    1.3.6.1.2.1.6.13.1.2.72.192.51.208.2.234.233.215.7.3|64x|8b896863
    1.3.6.1.2.1.6.13.1.3.72.192.51.208.2.234.233.215.7.3|2|3
    1.3.6.1.2.1.6.13.1.4.72.192.51.208.2.234.233.215.7.3|64x|4f1182fe
    1.3.6.1.2.1.6.13.1.5.72.192.51.208.2.234.233.215.7.3|2|3
    # Records: written 5, filtered out 28, deduplicated 0, broken 0, variated 0

Merge of multiple data files into a single data file is also supported:

.. code-block:: bash

    $ snmpsim-manage-records --input-file=tcp-mib.snmprec \
        --input-file=udp-mib.snmprec --sort-records \
        --deduplicate-records
    1.3.6.1.2.1.6.1.0|2|1
    1.3.6.1.2.1.6.2.0|2|4
    1.3.6.1.2.1.6.3.0|2|2
    1.3.6.1.2.1.6.4.0|2|4
    ...
    1.3.6.1.2.1.7.8.0|70|3896031866066683889
    1.3.6.1.2.1.7.9.0|70|3518073560493506800
    # Records: written 49, filtered out 0, deduplicated 0, broken 0, variated 0

Having string values more human-readable may be more convenient in the
course of adjusting simulation data, debugging etc. By default, strings in
simulation data are hexified. By passing such *.snmprec* file through
the *snmpsim-manage-records --escaped-strings* call, you can convert your
*.snmprec* data into Python string literal representation:

.. code-block:: bash

    $ head data/sample.snmprec
    1.3.6.1.2.1.55.1.5.1.8.2|4x|00127962f940
    $
    $ snmpsim-manage-records --source-record-type=snmprec  \
        --input-file=data/sample.snmprec --escaped-strings
    1.3.6.1.2.1.55.1.5.1.8.2|4e|\x00\x12yb\xf9@
    # Records: written 1, filtered out 0, deduplicated 0, broken 0, variated 0

.. _snmpsim-lint-records:

Checking data files
-------------------

Recordings taken from real devices occasionally hold values which no SNMP
agent can put back on the wire. The *snmpsim-lint-records* tool walks over
data files (or whole directories of them) and reports every record which
cannot be served, along with the records Simulator has to repair before
serving them:

.. code-block:: bash

    $ snmpsim-lint-records data/
    data/huawei-s2326.snmprec:812: WARNING: short OID value '0' is served as 0.0
    data/huawei-s2326.snmprec:836: ERROR: value evaluation error for tag '6', value '': empty OID value
    # Checked 3714 record(s) in 12 file(s): 1 error(s), 1 warning(s)

The tool exits with a non-zero status when errors are found, so it can be
used as a repository check. Pass *--quiet* to report errors only, or
*--strict* to fail on warnings as well.

Warnings point at values Simulator repairs on the fly. The most common one
is an OBJECT IDENTIFIER value made of a single arc, such as *0*: BER has no
representation for such an OID - the first two arcs always share the first
encoded sub-identifier - so the device must have sent *0.0* (the common
*zeroDotZero*), and that is what Simulator serves.

A warning also covers an integer the device sent outside of the range its
type allows: an INTEGER of *4294967295* is *-1* put on the wire unsigned,
five octets where an *Integer32* stops at four. Simulator records such a
value and serves the octets the device sent, rather than dropping the
record and hiding what the device does - the same goes for *Counter32*,
*Gauge32*, *Unsigned32*, *TimeTicks* and *Counter64* values above their
maximum. Note that a manager built on pyasn1, pysnmp among them, refuses to
decode such a value, while net-snmp reads it back as the device sent it.

A warning is given too for an Opaque that holds a BER REAL. net-snmp
wraps a float in an Opaque as a tag of its own, *9f78*, followed by four
octets of IEEE 754 single precision, and shows an Opaque holding a REAL as
bare octets rather than as a Float. That is how the walk conversion of
snmpsim before 2026.11.1 recorded *Opaque: Float* values, and it made the
number of what was left of the walk text after cutting the *Float:* prefix
off twice, so that *0.900000* was recorded as *0*. The warning gives the
number the REAL holds; convert the walk again if it is still there.

Records reported as errors cannot be served at all. Such a record is
answered with *noSuchInstance* on GET, and is stepped over on GETNEXT and
GETBULK, so that a single broken record does not truncate the walk of
everything behind it.

A record whose value a variation module makes, such as
``1.3.6.1.2.1.2.2.1.10.1|65:numeric|rate=1000``, is checked by the module
itself: lint loads the modules the way the responder does, from the same
search path or from *--variation-modules-dir*, but starts none of them, so
nothing is opened, sent or run. An error is a record the module cannot
serve: a parameter that is not a number, a *vlist* that is not made of
whole groups, a *value* that is not one of the record's type, an unknown
*kind* of the ``realistic`` module, a type before the colon snmprec does
not know. A warning is something the module passes over: a misspelt
parameter, an *op* or a *status* it does not know, a comparison other than
*eq*, *lt* and *gt*.

.. code-block:: bash

    $ snmpsim-lint-records data/
    data/pdu.snmprec:41: ERROR: realistic: unknown kind "tide" at 1.3.6.1.4.1.534.6.6.7.6.4.1.3.0.1
    data/switch.snmprec:7: WARNING: numeric: unknown parameter "rat", ignored
    data/switch.snmprec:9: WARNING: no variation module "realistc" in /usr/local/share/snmpsim/variation: the responder fails to answer this record unless one is loaded under that name

A module named in a record and not found is a warning rather than an error,
since the responder may load a module under another name with
*--variation-module-options*. The ``numeric``, ``realistic``, ``delay``,
``error``, ``writecache`` and ``notification`` modules check every
parameter; ``multiplex`` and ``redis`` check their keys, the snapshot
directory and the key space being there for the responder alone to find;
``sql`` and ``subprocess`` take a table name and a command line, and
nothing of them is checked. A module of your own is checked as well when
it defines ``check(oid, tag, value)``, which returns a list of
``(severity, message)`` pairs, the severity ``"ERROR"`` or ``"WARNING"``.
