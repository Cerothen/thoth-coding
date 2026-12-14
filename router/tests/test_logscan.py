"""The debug report's journal scanner: error blocks with context, repeats counted."""

import json

from thoth_router.agent import logscan


def journal(*records):
    lines, ts = [], 1765639000.0
    for source, message, priority in records:
        ts += 0.5
        lines.append(json.dumps({"__REALTIME_TIMESTAMP": str(int(ts * 1e6)), "PRIORITY": str(priority),
                                 "SYSLOG_IDENTIFIER": source, "MESSAGE": message}))
    return logscan.parse_journal_json("\n".join(lines))


def crash(cycle):
    return [
        ("systemd", "Started thoth-x.service.", 6),
        ("python", "Traceback (most recent call last):", 6),
        ("python", '  File "/opt/x/run.py", line 7, in <module>', 6),
        ("python", "OSError: [Errno 30] Read-only file system: 'data'", 6),
        ("systemd", "thoth-x.service: Main process exited, code=exited, status=1/FAILURE", 5),
        ("systemd", "thoth-x.service: Failed with result 'exit-code'.", 4),
        ("systemd", f"thoth-x.service: Scheduled restart job, restart counter is at {cycle}.", 6),
    ]


def test_crash_loop_is_one_counted_block_with_the_whole_traceback():
    records = [("python", "INFO ready", 6)]
    for cycle in range(1, 21):
        records += crash(cycle)
    text = logscan.summarize(journal(*records))
    assert text.count("Read-only file system") == 1      # one block for the whole loop
    assert "seen 20 times" in text and "restart counter is at 20" in text
    assert 'File "/opt/x/run.py"' in text and "Traceback" in text
    assert "Failed with result" in text


def test_context_lines_around_an_error_but_not_the_rest():
    records = [("app", f"INFO step {i}", 6) for i in range(20)]
    records[10] = ("app", "ERROR could not open the store", 6)
    text = logscan.summarize(journal(*records))
    assert "step 8" in text and "step 9" in text and "step 11" in text and "step 12" in text
    assert "step 7" not in text and "step 13" not in text


def test_warnings_get_their_own_section_after_errors():
    text = logscan.summarize(journal(("app", "WARNING disk nearly full", 6), ("app", "INFO ok", 6),
                                     ("app", "INFO ok", 6), ("app", "INFO ok", 6),
                                     ("app", "ERROR boom", 3)))
    assert text.index("Errors:") < text.index("Warnings:")
    assert "disk nearly full" in text.split("Warnings:")[1]


def test_quiet_log_gives_nothing():
    assert logscan.summarize(journal(("app", "INFO all fine", 6), ("app", "INFO still fine", 6))) == ""


def test_os_errors_are_caught_even_without_an_error_level():
    for line in ("open /var/lib/x: permission denied (errno 13)", "listen EADDRINUSE: address already in use :::3000",
                 "mkdir failed [Errno 30] Read-only file system", "socket: Connection refused",
                 "migration FAILURE on step 3", "Failed to start thoth-x.service.",
                 "Main process exited, code=killed, status=9/KILL", "child process exited with code 137"):
        assert logscan.summarize(journal(("svc", line, 6))), line


def test_clean_exits_are_not_errors():
    assert logscan.summarize(journal(("systemd", "Main process exited, code=exited, status=0/SUCCESS", 6))) == ""


def test_authalert_status_table_is_not_an_error():
    text = logscan.summarize(journal(
        ("thoth", "NAME          STATE   EXPIRES   LAST ERROR", 6),
        ("thoth", "claude        ok      12d       -", 6),
        ("systemd", "thoth-authalert.service: Deactivated successfully.", 6),
        ("systemd", "Finished thoth-authalert.service - Thoth credential check.", 6),
    ))
    assert text == ""


def test_tracebacks_logged_while_systemd_stops_the_service_are_left_out():
    entries = journal(
        ("systemd", "Stopping thoth-mcpo.service - bridge...", 6),
        ("python", "ERROR:    Traceback (most recent call last):", 3),
        ("python", '  File "/opt/mcpo/main.py", line 770, in lifespan', 6),
        ("python", "asyncio.exceptions.CancelledError", 3),
        ("systemd", "thoth-mcpo.service: Control process exited, code=killed, status=15/TERM", 4),
        ("systemd", "thoth-mcpo.service: Failed with result 'signal'.", 4),
        ("systemd", "Stopped thoth-mcpo.service - bridge.", 6),
        ("systemd", "Starting thoth-mcpo.service - bridge...", 6),
    )
    assert logscan.error_blocks(entries) == []
    assert logscan.summarize(entries) == ""
    # A crash outside a stop is still reported, with the note about the left-out lines.
    entries.append(logscan.Entry(entries[-1].ts + 60, "python", "OSError: [Errno 28] No space left on device", 3))
    text = logscan.summarize(entries)
    assert "No space left" in text and "left out" in text and "CancelledError" not in text


def test_caddy_request_logs_are_shortened_and_closed_streams_ignored():
    import json as _json
    from thoth_router.agent import logscan
    failed = _json.dumps({"level": "error", "logger": "http.log.error", "msg": "dial tcp 127.0.0.1:3000: connect: connection refused",
                          "request": {"method": "GET", "host": "code.example", "uri": "/ws/socket.io/?EIO=4",
                                      "headers": {"Remote-Name": ["Some Person"], "Cookie": ["secret"]}},
                          "status": 502})
    short = logscan.compact_access_log(failed)
    assert short == "error: dial tcp 127.0.0.1:3000: connect: connection refused GET /ws/socket.io/ status=502"
    closed = logscan.compact_access_log(_json.dumps({
        "level": "warn", "msg": "aborting with incomplete response", "upstream": "127.0.0.1:4000",
        "request": {"method": "GET", "uri": "/hub/api/services/mcpo/logs", "headers": {}}, "error": "reading: context canceled"}))
    entries = [logscan.Entry(1.0, "caddy", closed, 4)]
    assert "Remote-Name" not in short and "Cookie" not in short
    assert logscan.summarize(entries) == ""
    assert logscan.compact_access_log("plain line") == "plain line"


def test_known_harmless_start_up_lines_are_not_problems():
    from thoth_router.agent.logscan import Entry, _is_problem
    for message in (
        '{"level":"warn","logger":"admin","msg":"admin endpoint disabled"}',
        '{"level":"warn","logger":"http","msg":"HTTP/2 skipped because it requires TLS","network":"tcp"}',
        "File not found: /opt/thoth/code-server/4.150.0/lib/vscode/node_modules/vsda/rust/web/vsda.js",
        "2026-12-14 16:38:16,740 ERROR:searx.botdetection: X-Forwarded-For nor X-Real-IP header is set!",
        "WARNING: CORS_ALLOW_ORIGIN IS SET TO '*' - NOT RECOMMENDED FOR PRODUCTION DEPLOYMENTS.",
    ):
        assert not _is_problem(Entry(0.0, "x", message, 3)), message
    assert _is_problem(Entry(0.0, "x", "ERROR: something real broke", 6))
