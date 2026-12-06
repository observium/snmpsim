#
# The checks variation modules make of their records for snmpsim-lint-records
#
import os
import re

import pytest

import snmpsim

MODULES = os.path.join(os.path.dirname(snmpsim.__file__), "variation")


def load_check(name):
    """A module's check, loaded the way lint loads it: no init"""
    path = os.path.join(MODULES, name + ".py")
    ctx = {"path": path, "alias": name, "args": "", "moduleContext": {}}

    with open(path) as fl:
        exec(compile(fl.read(), path, "exec"), ctx)

    return ctx["check"]


def severities(problems):
    return [severity for severity, _ in problems]


def assert_problem(problems, severity, text):
    # the module's name is in front of a message once
    for _, message in problems:
        assert not re.match(r"(\w+): \1:", message), message

    assert any(
        found == severity and text in message for found, message in problems
    ), problems


# realistic


def test_realistic_reads_a_good_record():
    check = load_check("realistic")

    assert check("1.3.6", "65", "kind=counter,initial=1,rate=100,bits=32") == []


def test_realistic_reports_what_it_cannot_serve():
    check = load_check("realistic")

    assert_problem(
        check("1.3.6", "2", "kind=tide,base=1"), "ERROR", 'unknown kind "tide"'
    )
    assert_problem(check("1.3.6", "4", "kind=wave,base=1"), "ERROR", "is not a number")


# numeric


@pytest.mark.parametrize(
    "value",
    [
        "",
        "min=0,max=100,rate=2,function=sin",
        "function=pow%<time>%2,scale=0.5",
        "wrap=1,cumulative=1,atime=1,offset=3,deviation=2,initial=5",
        "rate=2,",
    ],
)
def test_numeric_reads_a_good_record(value):
    assert load_check("numeric")("1.3.6", "65", value) == []


@pytest.mark.parametrize(
    "value, text",
    [
        ("rate=fast", '"rate=fast" is not a number'),
        ("function=sinx", '"sinx" is not a function'),
        ("function=pi", '"pi" is not a function'),
        ("function=pow%<time>%two", 'argument "two"'),
        ("rate", '"rate" is not in key=value form'),
    ],
)
def test_numeric_reports_what_it_cannot_serve(value, text):
    assert_problem(load_check("numeric")("1.3.6", "65", value), "ERROR", text)


def test_numeric_warns_of_a_parameter_it_ignores():
    problems = load_check("numeric")("1.3.6", "65", "rat=2")

    assert problems == [("WARNING", 'numeric: unknown parameter "rat", ignored')]


# delay


@pytest.mark.parametrize(
    "tag, value",
    [
        ("2", "wait=100"),
        ("2", "wait=100,deviation=20,value=5"),
        ("4", "hexvalue=414243"),
        ("2", "vlist=eq:1:100:lt:5:200,tlist=gt:1364860800:1000000"),
        ("4", "value=public,wait=1,"),
    ],
)
def test_delay_reads_a_good_record(tag, value):
    assert load_check("delay")("1.3.6", tag, value) == []


@pytest.mark.parametrize(
    "tag, value, text",
    [
        ("2", "wait=soon", "delay: could not convert"),
        ("2", "vlist=eq:1", 'vlist "eq:1" is not made of groups of 3'),
        ("2", "vlist=eq:one:100", "delay: "),
        ("2", "tlist=gt:now:100", "delay: "),
        ("4", "hexvalue=4g", "delay: "),
        ("2", "value=many", 'value "many" cannot be served as type 2'),
    ],
)
def test_delay_reports_what_it_cannot_serve(tag, value, text):
    assert_problem(load_check("delay")("1.3.6", tag, value), "ERROR", text)


def test_delay_warns_of_what_it_ignores():
    problems = load_check("delay")("1.3.6", "2", "wiat=100,vlist=ne:1:100")

    assert ("WARNING", 'delay: unknown parameter "wiat", ignored') in problems
    assert ("WARNING", 'delay: unknown comparison "ne" in vlist, ignored') in problems
    assert "ERROR" not in severities(problems)


# error and writecache


@pytest.mark.parametrize("module", ["error", "writecache"])
@pytest.mark.parametrize(
    "tag, value",
    [
        ("2", "op=get,status=genError,value=5"),
        ("2", "op=set,vlist=eq:1:wrongValue:gt:10:commitFailed,value=1"),
        ("4", "hexvalue=414243,status=noAccess"),
        ("4x", "value=414243"),
        ("4", "value=public,"),
    ],
)
def test_errors_read_a_good_record(module, tag, value):
    assert load_check(module)("1.3.6", tag, value) == []


@pytest.mark.parametrize("module", ["error", "writecache"])
@pytest.mark.parametrize(
    "tag, value, text",
    [
        ("2", "vlist=eq:1", 'vlist "eq:1" is not made of groups of 3'),
        ("2", "vlist=eq:one:genError", ": "),
        ("2", "value=many", 'value "many" cannot be served as type 2'),
        ("2", "status", '"status" is not in key=value form'),
    ],
)
def test_errors_report_what_they_cannot_serve(module, tag, value, text):
    problems = load_check(module)("1.3.6", tag, value)

    assert_problem(problems, "ERROR", module + ": ")
    assert_problem(problems, "ERROR", text)


def test_writecache_reports_a_hexvalue_that_is_not_hex():
    problems = load_check("writecache")("1.3.6", "4", "hexvalue=4g")

    assert_problem(problems, "ERROR", 'hexvalue "4g" is not one of type 4')


@pytest.mark.parametrize("module", ["error", "writecache"])
def test_errors_warn_of_what_they_ignore(module):
    problems = load_check(module)(
        "1.3.6", "2", "stauts=genError,op=walk,status=tooSlow,vlist=ne:1:x:eq:2:y"
    )

    for text in (
        'unknown parameter "stauts"',
        'unknown op "walk"',
        'unknown status "tooSlow", no error is reported',
        'unknown comparison "ne" in vlist',
        'unknown status "x" in vlist',
        'unknown status "y" in vlist',
    ):
        assert_problem(problems, "WARNING", module + ": " + text)

    assert "ERROR" not in severities(problems)


# notification


def load_module(name):
    path = os.path.join(MODULES, name + ".py")
    ctx = {"path": path, "alias": name, "args": "", "moduleContext": {}}

    with open(path) as fl:
        exec(compile(fl.read(), path, "exec"), ctx)

    return ctx


@pytest.mark.parametrize(
    "value",
    [
        "version=2c,host=127.0.0.1,value=1",
        "version=1,host=127.0.0.1,op=get,uptime=12345,agentaddress=127.0.0.1,"
        "enterprise=1.3.6.1.4.1.20408,varbinds=1.3.6.1.2.1.1.1.0:s:test",
        "version=3,user=usr,authkey=authkey1,authproto=sha,privkey=privkey1,"
        "privproto=aes,host=localhost,ntftype=inform,port=1162,proto=udp6",
        "version=2c,host=127.0.0.1,vlist=eq:1:gt:5",
        # an SNMPv2c notification has no agent address to get wrong
        "version=2c,host=127.0.0.1,agentaddress=bogus,enterprise=x",
    ],
)
def test_notification_reads_a_good_record(value):
    assert load_check("notification")("1.3.6", "2", value) == []


@pytest.mark.parametrize(
    "value, text",
    [
        ("host=127.0.0.1", "unknown SNMP version None, nothing is sent"),
        ("version=3,host=127.0.0.1", "USM user not configured"),
        ("version=3,user=u,authproto=crc,host=h", "unknown auth proto crc"),
        ("version=3,user=u,privproto=rot13,host=h", "unknown privacy proto rot13"),
        ("version=2c", "target hostname not configured"),
        ("version=2c,host=h,proto=tcp", "unknown transport tcp"),
        ("version=2c,host=h,ntftype=alert", 'unknown ntftype "alert"'),
        ("version=2c,host=h,port=snmptrap", 'port "snmptrap" is not a number'),
        ("version=2c,host=h,op=walk", 'unknown op "walk"'),
        ("version=2c,host=h,varbinds=1.3.6:x:1", "varbinds: unknown type 'x'"),
        ("version=2c,host=h,varbinds=1.3.6:s", 'varbinds "1.3.6:s" is not made'),
        ("version=2c,host=h,uptime=soon", "uptime: "),
        ("version=2c,host=h,vlist=eq", 'vlist "eq" is not made of groups of 2'),
        ("version=2c,host=h,value=many", 'value "many" cannot be served as type 2'),
    ],
)
def test_notification_reports_what_it_cannot_send(value, text):
    assert_problem(load_check("notification")("1.3.6", "2", value), "ERROR", text)


def test_notification_warns_of_what_it_ignores():
    problems = load_check("notification")(
        "1.3.6", "2", "version=2c,host=h,hots=h,vlist=ne:1"
    )

    assert ("WARNING", 'notification: unknown parameter "hots", ignored') in problems
    assert (
        "WARNING",
        'notification: unknown comparison "ne" in vlist, ignored',
    ) in problems
    assert "ERROR" not in severities(problems)


def test_notification_reads_a_vlist():
    # it was read into the list it was being read from, and failed
    settings = load_module("notification")["parse"]("2", "vlist=eq:1:eq:2:gt:5")

    assert settings["vlist"] == {"eq": {1, 2}, "gt": 5}


# multiplex and redis


def test_multiplex_reads_a_good_record():
    check = load_check("multiplex")

    assert check("1.3.6", "4", "dir=variation/snapshots,period=10.0,wrap=1") == []
    assert check("1.3.6", "4", "dir=/tmp/snapshots,control=1.3.6.1.4.1.1") == []


@pytest.mark.parametrize(
    "value, text",
    [
        ("period=10", "snapshot directory not specified"),
        ("dir=s,period=soon", 'period "soon" is not a number'),
        ("dir=s,control=one.two", 'control "one.two" is not an OID'),
        ("dir", '"dir" is not in key=value form'),
    ],
)
def test_multiplex_reports_what_it_cannot_serve(value, text):
    assert_problem(load_check("multiplex")("1.3.6", "4", value), "ERROR", text)


def test_multiplex_warns_of_a_wrap_that_does_not_mean_off():
    problems = load_check("multiplex")("1.3.6", "4", "dir=s,wrap=0,perod=1")

    assert_problem(problems, "WARNING", 'wrap "0" turns wrapping on')
    assert_problem(problems, "WARNING", 'unknown parameter "perod"')
    assert "ERROR" not in severities(problems)


def test_redis_checks_its_keys():
    check = load_check("redis")

    assert check("1.3.6", "4", "key-spaces-id=1234,period=30,evalsha=abc") == []

    assert_problem(check("1.3.6", "4", "period=30"), "ERROR", "key-spaces-id")
    assert_problem(
        check("1.3.6", "4", "key-spaces-id=1,period=x"), "ERROR", 'period "x"'
    )
    assert_problem(check("1.3.6", "4", "key-spaces-id=1,ttl=5"), "WARNING", '"ttl"')


@pytest.mark.parametrize("module", ["sql", "subprocess"])
def test_modules_with_nothing_to_check_have_no_check(module):
    assert "check" not in load_module(module)


# what variate makes of the parameters parse reads


def test_delay_answers_with_its_value():
    module = load_module("delay")
    module["init"]()
    module["recordContext"] = {}

    context = dict(nextFlag=False, exactMatch=True, setFlag=False, origValue=None)

    answer = module["variate"]("1.3.6", "2", "wait=0,value=5,vlist=eq:1:0", **context)

    assert answer == ("1.3.6", "2", "5")
    assert module["recordContext"]["settings"]["vlist"] == {"eq": {1: 0}}


@pytest.mark.parametrize("module", ["delay", "error", "notification"])
def test_a_hexvalue_of_a_hex_type_cannot_be_served(module):
    # the module makes octets of the hexvalue, which the responder reads
    # as hex digits for a record of type 4x, and fails
    problems = load_check(module)("1.3.6", "4x", "hexvalue=414243,version=2c,host=h")

    assert_problem(problems, "ERROR", 'hexvalue "414243" cannot be served as type 4x')


@pytest.mark.parametrize("tag", ["4", "6", "64", "4x"])
def test_numeric_reports_a_type_that_holds_no_number(tag):
    assert_problem(
        load_check("numeric")("1.3.6", tag, "rate=1"),
        "ERROR",
        'type "%s" does not hold the numbers it makes' % tag,
    )


def test_delay_deviates_by_whole_milliseconds():
    # randrange() takes whole numbers only: a deviation failed every request
    module = load_module("delay")
    module["init"]()
    module["recordContext"] = {}

    context = dict(nextFlag=False, exactMatch=True, setFlag=False, origValue=None)

    for value in "wait=0,deviation=2,value=5", "wait=0,deviation=0.5,value=5":
        module["recordContext"] = {}
        assert module["variate"]("1.3.6", "2", value, **context)[2] == "5"
