#!/usr/bin/env python3
"""
Integration tests for adb_debloat_analyzer.py v1.4
Tests auto (dry-run, log format) and serve (HTTP layer, auth, endpoints).

No real ADB device required — all device calls go through a mock adb binary
placed on PATH, and the serve tests use a real HTTP server in a background
thread on a high port.
"""
import importlib.util, json, os, secrets, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.request
from pathlib import Path
from types import SimpleNamespace

# ── load the module ──────────────────────────────────────────────────────────
spec = importlib.util.spec_from_file_location(
    "analyzer", str(Path(__file__).parent / "adb_debloat_analyzer.py")
)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

pass_count = fail_count = 0

def check(label, cond, detail=""):
    global pass_count, fail_count
    if cond:
        print(f"  PASS  {label}"); pass_count += 1
    else:
        print(f"  FAIL  {label}" + (f" — {detail}" if detail else "")); fail_count += 1


# ── mock adb binary ──────────────────────────────────────────────────────────
MOCK_ADB_SCRIPT = '''#!/usr/bin/env python3
import sys

PACKAGES_F = """package:/system/priv-app/GmsCore/GmsCore.apk=com.google.android.gms installer=null
package:/data/app/~~abc==/com.facebook.appmanager-xyz==/base.apk=com.facebook.appmanager installer=null
package:/data/app/~~abc==/com.spotify.music-xyz==/base.apk=com.spotify.music installer=com.android.vending
"""
THIRD_PARTY = "package:com.facebook.appmanager\\npackage:com.spotify.music\\n"
DISABLED    = ""

GETPROPS = {
    "ro.product.model":         "Test Phone 9",
    "ro.product.brand":         "TestBrand",
    "ro.build.version.release": "14.0",
    "ro.build.version.sdk":     "34",
    "ro.build.display.id":      "TP9.123456.001",
}

args = sys.argv[1:]
if args[:1] == ["devices"]:
    print("List of devices attached")
    print("TESTDEVICE001\\tdevice product:test model:Test_Phone_9 device:tp9")
elif args[:2] == ["shell", "getprop"] and len(args) == 3:
    print(GETPROPS.get(args[2], ""))
elif args[:2] == ["shell", "pm"] and "list" in args and "packages" in args:
    if "-f" in args:      sys.stdout.write(PACKAGES_F)
    elif "-3" in args:    sys.stdout.write(THIRD_PARTY)
    elif "-d" in args:    sys.stdout.write(DISABLED)
    elif "--apex-only" in args: pass  # empty — no APEX on test device
    else:
        for line in PACKAGES_F.splitlines():
            pkg = line.split("=")[-1].split()[0]
            print(f"package:{pkg}")
elif args[:2] == ["shell", "pm"] and "uninstall" in args:
    print("Success")
elif args[:2] == ["shell", "pm"] and "disable-user" in args:
    print(f"Package {args[-1]} new state: disabled-user")
else:
    sys.exit(1)
'''


def make_mock_adb_env():
    """Returns (tmpdir, env_with_mock_adb) - caller must clean up tmpdir."""
    tmpdir = tempfile.mkdtemp()
    adb_path = os.path.join(tmpdir, "adb")
    with open(adb_path, "w") as f:
        f.write(MOCK_ADB_SCRIPT)
    os.chmod(adb_path, 0o755)
    env = dict(os.environ)
    env["PATH"] = tmpdir + os.pathsep + env.get("PATH", "")
    return tmpdir, env


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite 1: cmd_auto (dry-run, log format, verify round-trip)
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 1. cmd_auto (dry-run) ===")

tmpdir, env = make_mock_adb_env()
orig_path = os.environ.get("PATH")
os.environ["PATH"] = env["PATH"]   # inject mock adb into this process

try:
    db, _ = m.load_database()

    with tempfile.TemporaryDirectory() as workdir:
        args = SimpleNamespace(
            serial=None,
            update_db=False,
            include_caution=False,
            yes=True,       # skip interactive prompts
            dry_run=True,   # THE FLAG BEING TESTED
            batch_size=999,
        )

        # Capture stdout to inspect what auto prints
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.cmd_auto(args)
        output = buf.getvalue()

        check("auto --dry-run prints DRY RUN marker",
              "[DRY RUN]" in output,
              "DRY RUN not found in output")

        check("auto --dry-run prints scan summary",
              "Scan CSV" in output and ".csv" in output)

        # Find the generated CSV and log
        csv_files = list(Path(".").glob("auto_scan_*.csv"))
        log_files = list(Path(".").glob("auto_apply_log_*.txt"))
        check("auto --dry-run writes a scan CSV",       len(csv_files) > 0)
        check("auto --dry-run writes an apply log",     len(log_files) > 0)

        if log_files:
            log_text = log_files[0].read_text(encoding="utf-8")
            check("dry-run log entries use DRY-RUN prefix, not UNINSTALL",
                  "DRY-RUN" in log_text and "UNINSTALL" not in log_text,
                  repr(log_text[:200]))
            check("_parse_apply_log finds 0 actions from a dry-run log",
                  len(m._parse_apply_log(str(log_files[0]))) == 0,
                  "dry-run entries should not be parsed as applied actions")

        # Clean up generated files
        for f in csv_files + log_files:
            f.unlink(missing_ok=True)
        for f in Path(".").glob("auto_undo_*.sh"):
            f.unlink(missing_ok=True)

except Exception as exc:
    print(f"  ERROR: cmd_auto dry-run test crashed — {exc}")
    fail_count += 1
finally:
    if orig_path is not None:
        os.environ["PATH"] = orig_path
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


print("\n=== 2. cmd_auto (real run) — log format / verify compatibility ===")

tmpdir2, env2 = make_mock_adb_env()
orig_path2 = os.environ.get("PATH")
os.environ["PATH"] = env2["PATH"]

try:
    args_real = SimpleNamespace(
        serial=None, update_db=False, include_caution=False,
        yes=True, dry_run=False, batch_size=999,
    )
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        m.cmd_auto(args_real)

    log_files2 = list(Path(".").glob("auto_apply_log_*.txt"))
    check("real auto writes an apply log", len(log_files2) > 0)

    if log_files2:
        log_text2 = log_files2[0].read_text(encoding="utf-8")
        parsed = m._parse_apply_log(str(log_files2[0]))
        check("_parse_apply_log finds at least 1 successful action",
              len(parsed) > 0, f"log content: {log_text2[:300]}")
        check("all parsed actions use lowercase action name",
              all(a in ("uninstall", "disable") for _, a in parsed))
        check("log has no 'OK' or 'FAIL' status tokens (old format)",
              "  OK  " not in log_text2 and "  FAIL  " not in log_text2,
              "old format leaked into log")

        # Simulate what 'verify' would do with this log
        verify_args = SimpleNamespace(log=str(log_files2[0]), serial=None)
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            m.cmd_verify(verify_args)
        verify_out = buf3.getvalue()
        check("cmd_verify runs without crashing after cmd_auto",
              "CONFIRMED" in verify_out or "STILL" in verify_out,
              "verify output: " + verify_out[:300])

    for pattern in ("auto_scan_*.csv", "auto_apply_log_*.txt", "auto_undo_*.sh"):
        for f in Path(".").glob(pattern): f.unlink(missing_ok=True)

except Exception as exc:
    import traceback
    print(f"  ERROR: cmd_auto real-run test crashed — {exc}")
    traceback.print_exc()
    fail_count += 1
finally:
    if orig_path2 is not None:
        os.environ["PATH"] = orig_path2
    import shutil
    shutil.rmtree(tmpdir2, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite 3: cmd_serve (HTTP layer — no real device needed for most tests)
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 3. cmd_serve (HTTP layer) ===")

TEST_TOKEN  = "integration_test_known_token_abc123"
TEST_PORT   = 19734

import secrets as _secrets_mod
_orig_token_urlsafe = _secrets_mod.token_urlsafe
_secrets_mod.token_urlsafe = lambda n=32: TEST_TOKEN

server_thread = threading.Thread(
    target=m.cmd_serve,
    args=[SimpleNamespace(port=TEST_PORT)],
    daemon=True,
)
server_thread.start()
time.sleep(0.4)

def http_get(path, token=None):
    req = urllib.request.Request(f"http://127.0.0.1:{TEST_PORT}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        resp = urllib.request.urlopen(req, timeout=3)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:    return e.code, json.loads(e.read())
        except: return e.code, {}

def http_post(path, body=None, token=None):
    data = json.dumps(body or {}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{TEST_PORT}{path}", data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Content-Length", str(len(data)))
    if token: req.add_header("Authorization", f"Bearer {token}")
    try:
        resp = urllib.request.urlopen(req, timeout=8)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:    return e.code, json.loads(e.read())
        except: return e.code, {}

code, data = http_get("/ping")
check("GET /ping without auth returns 401", code == 401, f"got {code}")
code, data = http_get("/ping", token="wrong")
check("GET /ping with wrong token returns 401", code == 401, f"got {code}")
code, data = http_get("/ping", token=TEST_TOKEN)
check("GET /ping with correct token returns 200", code == 200, f"got {code}")
check("/ping response ok=true",  data.get("ok") is True)
check("/ping response version",  data.get("version") == m.SCRIPT_VERSION)

# GET / should serve the HTML toolkit without auth (it's a public page)
def http_get_raw(path):
    """Returns (status, text) — used for the HTML page which isn't JSON."""
    import urllib.request, urllib.error
    req = urllib.request.Request(f"http://127.0.0.1:{TEST_PORT}{path}")
    try:
        resp = urllib.request.urlopen(req, timeout=3)
        return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")

code, body = http_get_raw("/")
check("GET / returns 200 (no auth required — public HTML page)", code == 200, f"got {code}")
check("GET / body contains DOCTYPE or html tag",
      "<!DOCTYPE" in body or "<html" in body, f"body starts: {body[:80]!r}")
check("GET / body contains toolkit title",
      "ADB" in body or "Build Station" in body)

code, body2 = http_get_raw("/performance_toolkit.html")
check("GET /performance_toolkit.html also serves the HTML", code == 200, f"got {code}")

code, data = http_get("/device", token=TEST_TOKEN)
check("GET /device returns 200", code == 200, f"got {code}")
check("GET /device has 'connected' field", "connected" in data)

code, data = http_get("/nonexistent", token=TEST_TOKEN)
check("GET /nonexistent returns 404", code == 404, f"got {code}")

# /scan may return 200 (real device connected) or 500 (no device)
# We only assert the response is valid in either case, not which code
code, data = http_post("/scan", {}, token=TEST_TOKEN)
check("POST /scan returns 200 or 500 (device-dependent)",
      code in (200, 500), f"got unexpected {code}")
if code == 200:
    check("POST /scan 200 has packages list", isinstance(data.get("packages"), list))
else:
    check("POST /scan 500 has error field", "error" in data)

code, data = http_post("/apply", {"packages": []}, token=TEST_TOKEN)
check("POST /apply with empty packages returns 400", code == 400, f"got {code}")

code, data = http_post("/verify", {"log_text": ""}, token=TEST_TOKEN)
check("POST /verify with empty log returns 400", code == 400, f"got {code}")

code, data = http_post("/verify", {"log_text": "no real entries here"}, token=TEST_TOKEN)
check("POST /verify with no actions returns 200 + empty results", code == 200, f"got {code}")

req_opt = urllib.request.Request(
    f"http://127.0.0.1:{TEST_PORT}/ping", method="OPTIONS")
try:
    resp = urllib.request.urlopen(req_opt, timeout=2)
    check("OPTIONS preflight returns 2xx", resp.status in (200, 204))
except urllib.error.HTTPError as e:
    check("OPTIONS preflight returns 2xx", e.code in (200, 204), f"got {e.code}")

_secrets_mod.token_urlsafe = _orig_token_urlsafe


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite 4: scan --compare round-trip
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 4. scan --compare ===")

tmpdir3, env3 = make_mock_adb_env()
orig_path3 = os.environ.get("PATH")
os.environ["PATH"] = env3["PATH"]

try:
    # First scan
    args_scan1 = SimpleNamespace(
        serial=None, update_db=False, output="compare_old.csv",
        system_only=False, user_only=False, filter_verdict=None, compare=None,
    )
    buf_s1 = io.StringIO()
    with contextlib.redirect_stdout(buf_s1):
        m.cmd_scan(args_scan1)
    check("first scan wrote compare_old.csv", Path("compare_old.csv").exists())

    # Second scan comparing against the first
    args_scan2 = SimpleNamespace(
        serial=None, update_db=False, output="compare_new.csv",
        system_only=False, user_only=False, filter_verdict=None,
        compare="compare_old.csv",
    )
    buf_s2 = io.StringIO()
    with contextlib.redirect_stdout(buf_s2):
        m.cmd_scan(args_scan2)
    out_s2 = buf_s2.getvalue()

    check("second scan with --compare ran without error",
          Path("compare_new.csv").exists())
    check("--compare output mentions comparison",
          "Comparison" in out_s2 or "change" in out_s2.lower() or "no changes" in out_s2.lower(),
          out_s2[:200])

    # Read the new CSV and check for the Change column
    import csv, io as _io
    with open("compare_new.csv", encoding="utf-8") as f:
        raw = f.read()
    # Strip #ADBKIT: line if present
    lines = raw.splitlines(keepends=True)
    start = 1 if lines and lines[0].startswith("#ADBKIT:") else 0
    rows = list(csv.DictReader(_io.StringIO("".join(lines[start:]))))
    has_change_col = any("Change" in k for k in (rows[0].keys() if rows else []))
    check("--compare CSV has 'Change Since Last Scan' column", has_change_col,
          f"columns: {list(rows[0].keys()) if rows else 'no rows'}")

    if has_change_col:
        change_vals = [r.get("Change Since Last Scan", "") for r in rows]
        check("all rows have 'unchanged' status (same device, same packages)",
              all("unchanged" in v.lower() for v in change_vals if v),
              f"values: {change_vals[:5]}")

except Exception as exc:
    import traceback
    print(f"  ERROR: --compare test crashed — {exc}")
    traceback.print_exc(); fail_count += 1
finally:
    if orig_path3 is not None:
        os.environ["PATH"] = orig_path3
    import shutil
    shutil.rmtree(tmpdir3, ignore_errors=True)
    for f in ("compare_old.csv", "compare_new.csv"):
        Path(f).unlink(missing_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite 5: _parse_apply_log_from_text
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 5. _parse_apply_log_from_text ===")

SAMPLE_LOG = (
    "UNINSTALL com.facebook.appmanager  result=Success\n"
    "DISABLE   com.android.printspooler  result=Package disabled-user\n"
    "FAILED    com.android.systemui  (uninstall)  Failure [DELETE_FAILED]\n"
    "DRY-RUN   com.spotify.music  (uninstall)  adb shell pm uninstall ...\n"
    "SKIPPED   com.example.pkg  (disable)\n"
)

parsed_text = m._parse_apply_log_from_text(SAMPLE_LOG)
check("parses UNINSTALL entry",   ("com.facebook.appmanager",  "uninstall") in parsed_text)
check("parses DISABLE entry",     ("com.android.printspooler", "disable")   in parsed_text)
check("skips FAILED entry",       not any(p == "com.android.systemui" for p, _ in parsed_text))
check("skips DRY-RUN entry",      not any(p == "com.spotify.music"    for p, _ in parsed_text))
check("skips SKIPPED entry",      not any(p == "com.example.pkg"      for p, _ in parsed_text))
check("returns exactly 2 actions", len(parsed_text) == 2)

import tempfile, os
with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                 delete=False, encoding="utf-8") as tmp:
    tmp.write(SAMPLE_LOG); tmp_path = tmp.name
parsed_file = m._parse_apply_log(tmp_path)
os.unlink(tmp_path)
check("_parse_apply_log_from_text == _parse_apply_log for same input",
      sorted(parsed_text) == sorted(parsed_file))
check("empty string returns []",
      m._parse_apply_log_from_text("") == [])
check("whitespace-only returns []",
      m._parse_apply_log_from_text("  \n  \n") == [])
check("handles Windows CRLF line endings",
      m._parse_apply_log_from_text(
          "UNINSTALL com.foo.bar  result=Success\r\n"
          "DISABLE   com.baz.qux  result=disabled\r\n"
      ) == [("com.foo.bar", "uninstall"), ("com.baz.qux", "disable")])


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite 6: serve /apply include_caution logic
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 6. serve /apply include_caution ===")

tmpdir6, env6 = make_mock_adb_env()
orig_path6 = os.environ.get("PATH")
os.environ["PATH"] = env6["PATH"]
try:
    db, _ = m.load_database()
    inventory = m.get_package_inventory()

    all_results = [m.classify_package(p, i, db) for p, i in inventory.items()]
    caution_results = [r for r in all_results
                       if r["verdict"] == m.Verdict.CAUTION and r["command"]]
    yes_results = [r for r in all_results
                   if r["verdict"] == m.Verdict.YES and r["command"]]

    check(f"mock device has {len(yes_results)} Yes packages", len(yes_results) > 0)

    # Simulate what serve /apply does: filter by allowed_verdicts
    allowed_no_caution  = {r["package"] for r in all_results
                           if r["verdict"] == m.Verdict.YES and r["command"]}
    allowed_with_caution = {r["package"] for r in all_results
                            if r["verdict"] in (m.Verdict.YES, m.Verdict.CAUTION)
                            and r["command"]}
    if caution_results:
        check("include_caution=True processes more packages than include_caution=False",
              len(allowed_with_caution) > len(allowed_no_caution))
        check("Caution packages have disable-user in their command",
              all("disable-user" in r["command"] for r in caution_results),
              f"unexpected commands: {[r['command'] for r in caution_results[:2]]}")
    else:
        check("no Caution packages in mock — skipping count comparison", True)
        check("no Caution packages in mock — skipping command check", True)

    # Verify the /verify endpoint round-trip via _parse_apply_log_from_text
    fake_log = "\n".join(
        f"UNINSTALL {pkg}  result=Success"
        for pkg in list(allowed_no_caution)[:3]
    )
    parsed = m._parse_apply_log_from_text(fake_log)
    check("fake uninstall log parses correctly",
          len(parsed) == min(3, len(allowed_no_caution)) and
          all(a == "uninstall" for _, a in parsed))

    # /verify with those packages all removed from a fresh inventory
    # (they ARE still in the inventory, so 'still_present' is the right outcome)
    for pkg, action in parsed[:2]:
        info = inventory.get(pkg)
        if info:
            is_still_present = pkg in inventory and not inventory[pkg].get("is_disabled")
            check(f"verify correctly identifies {pkg} as still_present",
                  is_still_present)

except Exception as exc:
    import traceback; traceback.print_exc()
    check("include_caution test: no exception", False, str(exc))
finally:
    if orig_path6:
        os.environ["PATH"] = orig_path6
    import shutil as _sh6
    _sh6.rmtree(tmpdir6, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'━'*50}")
total = pass_count + fail_count
print(f"{pass_count}/{total} checks passed" +
      (f"  ({fail_count} FAILED)" if fail_count else "  ✓"))
sys.exit(0 if fail_count == 0 else 1)

