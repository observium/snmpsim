import os
import sys

from snmpsim.commands.lint import main as lint_main

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def run_lint(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["snmpsim-lint-records"] + list(args))
    return lint_main()


def test_lint_reports_broken_and_repaired_records(monkeypatch, capsys):
    data_dir = os.path.join(BASE_DIR, "data", "short-oid")

    rc = run_lint(monkeypatch, data_dir)

    out = capsys.readouterr().out

    assert rc == 1
    assert "public.snmprec:5: WARNING: short OID value '0' is served as 0.0" in out
    assert "public.snmprec:6: ERROR" in out


def test_lint_accepts_valid_records(monkeypatch, capsys):
    data_dir = os.path.join(BASE_DIR, "data", "UPS")

    rc = run_lint(monkeypatch, data_dir)

    out = capsys.readouterr().out

    assert rc == 0
    assert "ERROR" not in out
    assert "WARNING" not in out


def test_lint_strict_fails_on_warnings(monkeypatch, capsys, tmp_path):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text("1.3.6.1.2.1.47.1.1.1.1.3.1|6|0\n")

    assert run_lint(monkeypatch, str(data_file)) == 0
    assert run_lint(monkeypatch, "--strict", str(data_file)) == 1

    assert "WARNING" in capsys.readouterr().out


def test_lint_accepts_valid_variation_records(monkeypatch, capsys):
    data_dir = os.path.join(BASE_DIR, "data", "writecache")

    rc = run_lint(monkeypatch, "--strict", data_dir)

    assert rc == 0
    assert "ERROR" not in capsys.readouterr().out


def test_lint_reports_a_record_the_module_cannot_read(monkeypatch, capsys):
    data_dir = os.path.join(BASE_DIR, "data", "realistic")

    rc = run_lint(monkeypatch, data_dir)

    out = capsys.readouterr().out

    assert rc == 1
    assert 'public.snmprec:9: ERROR: realistic: unknown kind "tide"' in out
    assert out.count("ERROR") == 1


def test_lint_reports_an_unknown_type_before_the_module(monkeypatch, capsys, tmp_path):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text(
        "1.3.6.1.2.1.1.3.0|99:realistic|kind=counter,rate=100\n"
        "1.3.6.1.2.1.1.5.0|4x:writecache|value=6869\n"
    )

    assert run_lint(monkeypatch, str(data_file)) == 1

    out = capsys.readouterr().out

    assert 'public.snmprec:1: ERROR: unknown type "99"' in out
    assert "public.snmprec:2:" not in out


def test_lint_warns_of_a_module_it_does_not_find(monkeypatch, capsys, tmp_path):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text("1.3.6.1.2.1.1.3.0|67:realistc|kind=counter,rate=100\n")

    assert run_lint(monkeypatch, str(data_file)) == 0

    out = capsys.readouterr().out

    assert 'public.snmprec:1: WARNING: no variation module "realistc"' in out

    assert run_lint(monkeypatch, "--strict", str(data_file)) == 1


def test_lint_runs_the_check_of_a_module_of_its_own(monkeypatch, capsys, tmp_path):
    modules = tmp_path / "modules"
    modules.mkdir()

    # the directories given replace the built-in modules, as they do for
    # the responder: this numeric is the only one there is
    (modules / "numeric.py").write_text(
        "def check(oid, tag, value):\n"
        "    return [('ERROR', 'mine: %s %s %s' % (oid, tag, value))]\n"
    )

    # one without a check, and one that cannot be loaded here
    (modules / "plain.py").write_text(
        "def variate(oid, tag, value, **context):\n    pass\n"
    )
    (modules / "broken.py").write_text("raise ImportError('no driver')\n")

    data_file = tmp_path / "public.snmprec"
    data_file.write_text(
        "1.3.6.1.2.1.1.3.0|67:numeric|rate=100\n"
        "1.3.6.1.2.1.1.4.0|4:plain|anything\n"
        "1.3.6.1.2.1.1.5.0|4:broken|anything\n"
        "1.3.6.1.2.1.1.6.0|4:broken|anything\n"
    )

    args = "--variation-modules-dir", str(modules), str(data_file)

    assert run_lint(monkeypatch, *args) == 1

    out = capsys.readouterr().out

    assert "public.snmprec:1: ERROR: mine: 1.3.6.1.2.1.1.3.0 67 rate=100" in out
    assert "public.snmprec:2:" not in out

    # told once, not for every record
    assert out.count('variation module "broken" could not be loaded') == 1
    assert "no driver" in out


def test_lint_reports_out_of_range_values(monkeypatch, capsys):
    data_dir = os.path.join(BASE_DIR, "data", "out-of-range")

    rc = run_lint(monkeypatch, data_dir)

    out = capsys.readouterr().out

    assert rc == 0
    assert (
        "public.snmprec:3: WARNING: value 4294967295 is outside the Integer32 "
        "range -2147483648..2147483647, served as recorded" in out
    )


def test_lint_reports_a_real_inside_an_opaque(monkeypatch, capsys, tmp_path):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text(
        # REAL 0, written escaped: what the old walk conversion made of 0.900000
        "1.3.6.1.4.1.2021.10.1.6.1|68e|\\t\\x00\n"
        # REAL 0.49, written in hex
        "1.3.6.1.4.1.2021.10.1.6.2|68x|0906033439452d32\n"
        # REAL 1.529297, escaped
        "1.3.6.1.4.1.2021.10.1.6.3|68e|\\t\\x0b\\x031529297E-6\n"
    )

    assert run_lint(monkeypatch, str(data_file)) == 0
    assert run_lint(monkeypatch, "--strict", str(data_file)) == 1

    out = capsys.readouterr().out

    for line_no, number in (1, "0"), (2, "0.49"), (3, "1.529297"):
        assert (
            "public.snmprec:%d: WARNING: Opaque holds a BER REAL, %s, which "
            "net-snmp does not read as an Opaque Float, served as recorded"
            % (line_no, number)
        ) in out


def test_lint_tells_any_real_inside_an_opaque(monkeypatch, capsys, tmp_path):
    reals = [
        # the special values of X.690 8.5.9
        ("090140", "inf"),
        ("090141", "-inf"),
        ("090142", "nan"),
        ("090143", "-0"),
        # the same with a long form length
        ("09810142", "nan"),
        ("09810143", "-0"),
        # beyond a float: 1 * 2**1024, a 3-octet exponent, 500 decimal digits
        ("090481040001", "too large for a float"),
        ("0906820fffffff01", "too large for a float"),
        ("098201f501" + "31" * 500, "too large for a float"),
        # decimal REALs 1E400 and -1E400, which a float makes infinite
        ("0906033145343030", "too large for a float"),
        ("0907032d3145343030", "too large for a float"),
    ]
    data_file = tmp_path / "public.snmprec"
    data_file.write_text(
        "".join(
            "1.3.6.1.4.1.2021.10.1.6.%d|68x|%s\n" % (index, octets)
            for index, (octets, _) in enumerate(reals, 1)
        )
    )

    assert run_lint(monkeypatch, str(data_file)) == 0

    out = capsys.readouterr().out

    assert out.count("WARNING: Opaque holds a BER REAL") == len(reals)

    for line_no, (_, number) in enumerate(reals, 1):
        warning = "public.snmprec:%d: WARNING: Opaque holds a BER REAL, %s,"
        assert warning % (line_no, number) in out


def test_lint_accepts_opaque_floats_and_other_payloads(monkeypatch, capsys, tmp_path):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text(
        # net-snmp's Opaque Float 0.9, in hex and escaped
        "1.3.6.1.4.1.2021.10.1.6.1|68x|9f78043f666666\n"
        "1.3.6.1.4.1.2021.10.1.6.2|68e|\\x9fx\\x04?fff\n"
        # an Opaque Double, Counter64 and UInt64
        "1.3.6.1.4.1.2021.10.1.6.3|68x|9f79083feccccccccccccd\n"
        "1.3.6.1.4.1.2021.10.1.6.4|68x|9f760101\n"
        "1.3.6.1.4.1.2021.10.1.6.5|68x|9f7b0101\n"
        # raw octets, empty, text
        "1.3.6.1.4.1.2021.10.1.6.6|68x|0a0b0c0d\n"
        "1.3.6.1.4.1.2021.10.1.6.7|68|\n"
        "1.3.6.1.4.1.2021.10.1.6.8|68|some text\n"
        # a REAL tag with the octets after it not a REAL of that length
        "1.3.6.1.4.1.2021.10.1.6.9|68x|09\n"
        "1.3.6.1.4.1.2021.10.1.6.10|68x|090600\n"
        "1.3.6.1.4.1.2021.10.1.6.11|68x|0900ff\n"
    )

    assert run_lint(monkeypatch, "--strict", str(data_file)) == 0
    assert "WARNING" not in capsys.readouterr().out


def test_lint_accepts_the_variation_records_shipped(monkeypatch, capsys):
    # every module's example data, multiplex and sql with no type before
    # the module among them
    data_dir = os.path.join(BASE_DIR, "..", "snmpsim", "data", "variation")

    rc = run_lint(monkeypatch, "--strict", data_dir)

    out = capsys.readouterr().out

    assert rc == 0, out
    assert "WARNING" not in out


def test_lint_leaves_walk_records_alone(monkeypatch, capsys, tmp_path):
    # the type of a walk record ends in a colon, which is not a module
    data_file = tmp_path / "public.snmpwalk"
    data_file.write_text(".1.3.6.1.2.1.1.3.0 = Timeticks: (2) 0:00:00.02\n")

    assert run_lint(monkeypatch, "--strict", str(data_file)) == 0
    assert "unknown type" not in capsys.readouterr().out


def test_lint_takes_a_colon_with_no_module_for_a_plain_record(
    monkeypatch, capsys, tmp_path
):
    data_file = tmp_path / "public.snmprec"
    data_file.write_text("1.3.6.1.2.1.1.1.0|4:|hello\n1.3.6.1.2.1.1.2.0|2:|abc\n")

    assert run_lint(monkeypatch, str(data_file)) == 1

    out = capsys.readouterr().out

    assert "public.snmprec:1:" not in out
    assert "public.snmprec:2: ERROR: value evaluation error" in out
    assert "no variation module" not in out


def test_lint_survives_a_module_of_its_own_that_misbehaves(
    monkeypatch, capsys, tmp_path
):
    modules = tmp_path / "modules"
    modules.mkdir()

    (modules / "odd.py").write_text(
        "def check(oid, tag, value):\n    return ['oops']\n"
    )
    (modules / "leaving.py").write_text("import sys\nsys.exit(3)\n")

    data_file = tmp_path / "public.snmprec"
    data_file.write_text("1.3.6.1.2.1.1.1.0|4:odd|x\n1.3.6.1.2.1.1.2.0|4:leaving|x\n")

    assert (
        run_lint(monkeypatch, "--variation-modules-dir", str(modules), str(data_file))
        == 1
    )

    out = capsys.readouterr().out

    assert "public.snmprec:1: ERROR: odd: the check of the record failed" in out
    assert (
        'public.snmprec:2: WARNING: variation module "leaving" could not be loaded'
        in out
    )
