"""Integration tests for dot_local/bin/executable_workspace-service."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "dot_local/bin/executable_workspace-service"
LEDGER_SCRIPT = REPO / "dot_local/bin/executable_ledger"
S6_SVSCAN = Path("/command/s6-svscan")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _MockCaddyHandler(BaseHTTPRequestHandler):
    caddy_dir: Path
    hostname: str
    ignore_hosts: set[str]
    delay_hosts: dict[str, float]

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        host = (self.headers.get("Host") or "").split(":", 1)[0]
        suffix = f".{self.hostname}"
        if host.endswith(suffix):
            sub = host[: -len(suffix)]
            if sub not in self.ignore_hosts and (self.caddy_dir / f"{sub}.caddy").is_file():
                delay = self.delay_hosts.get(sub, 0.0)
                if delay:
                    time.sleep(delay)
                self.send_response(200)
                self.send_header("Via", "1.1 Caddy")
                self.end_headers()
                self.wfile.write(b"ok")
                return
        self.send_response(308)
        self.send_header("Location", f"https://{host}/")
        self.send_header("Server", "Caddy")
        self.end_headers()


class WorkspaceServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        if not S6_SVSCAN.is_file():
            self.skipTest("/command/s6-svscan is not installed")
        self.tmp = tempfile.TemporaryDirectory(prefix="ws-svc-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scandir = self.root / "user-services"
        self.scandir.mkdir()
        self.caddy_dir = self.root / "caddy"
        self.caddy_dir.mkdir()
        self.caddyfile = self.root / "Caddyfile"
        self.caddyfile.write_text(f"import {self.caddy_dir}/*.caddy\n", encoding="utf-8")
        self.workdir = self.root / "work"
        self.workdir.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.hostname = "test-ws.example.test"

        # Expose workspace-service and ledger on PATH for ledger clean tests.
        ws_link = self.bin_dir / "workspace-service"
        shutil.copy2(SCRIPT, ws_link)
        os.chmod(ws_link, 0o755)
        ledger_link = self.bin_dir / "ledger"
        shutil.copy2(LEDGER_SCRIPT, ledger_link)
        os.chmod(ledger_link, 0o755)

        self.svscan: subprocess.Popen[bytes] | None = None
        self._start_svscan()
        self.addCleanup(self._stop_svscan)

        # Start mock local Caddy HTTP listener.
        caddy_dir = self.caddy_dir
        hostname = self.hostname
        self.ignore_hosts: set[str] = set()
        self.delay_hosts: dict[str, float] = {}

        class Handler(_MockCaddyHandler):
            pass

        Handler.caddy_dir = caddy_dir
        Handler.hostname = hostname
        Handler.ignore_hosts = self.ignore_hosts
        Handler.delay_hosts = self.delay_hosts
        self.mock_caddy = HTTPServer(("127.0.0.1", 0), Handler)
        self.mock_caddy_port = self.mock_caddy.server_address[1]
        self.mock_thread = threading.Thread(target=self.mock_caddy.serve_forever, daemon=True)
        self.mock_thread.start()
        self.addCleanup(self.mock_caddy.shutdown)
        self.addCleanup(self.mock_caddy.server_close)

        self.env = os.environ.copy()
        self.env.update(
            {
                "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
                "WORKSPACE_SERVICES_DIR": str(self.scandir),
                "WORKSPACE_SERVICES_CADDY_DIR": str(self.caddy_dir),
                "WORKSPACE_SERVICES_CADDYFILE": str(self.caddyfile),
                "WORKSPACE_SERVICES_HOSTNAME": self.hostname,
                "WORKSPACE_SERVICES_CADDY_CHECK_URL": f"http://127.0.0.1:{self.mock_caddy_port}/",
                "SKATE_STORE": str(self.root / "skate"),
                "LEDGER_DB": "test-thread-1",
                "T3CODE_THREAD_ID": "test-thread-1",
            }
        )

    def _start_svscan(self) -> None:
        self.svscan = subprocess.Popen(
            [str(S6_SVSCAN), "--", str(self.scandir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if (self.scandir / ".s6-svscan" / "control").exists():
                break
            time.sleep(0.05)
        self.assertTrue((self.scandir / ".s6-svscan" / "control").exists(), "s6-svscan failed to start")

    def _stop_svscan(self) -> None:
        if self.svscan and self.svscan.poll() is None:
            self.svscan.terminate()
            try:
                self.svscan.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.svscan.kill()
                self.svscan.wait(timeout=5)
        self.svscan = None

    def run_cli(self, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            [str(self.bin_dir / "workspace-service"), *args],
            text=True,
            capture_output=True,
            timeout=25,
            env=env or self.env,
        )
        if check:
            self.assertEqual(proc.returncode, 0, f"args={args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
        return proc

    def test_http_service_lifecycle_caddy_logs_and_ledger(self) -> None:
        port = free_port()
        (self.workdir / "index.html").write_text("hello-ws-service\n", encoding="utf-8")

        res = self.run_cli(
            "up",
            "demo-site",
            "--cwd",
            str(self.workdir),
            "--port",
            str(port),
            "--caddy",
            "--json",
            "--",
            sys.executable,
            "-u",
            "-m",
            "http.server",
            str(port),
            "--bind",
            "127.0.0.1",
        )
        rec = json.loads(res.stdout)
        self.assertEqual(rec["name"], "demo-site")
        self.assertEqual(rec["state"], "up")
        self.assertEqual(rec["port"], port)
        self.assertEqual(rec["url"], f"https://demo-site.{self.hostname}")
        self.assertIsNotNone(rec["pid"])

        # Caddy fragment exists with management marker.
        fragment = self.caddy_dir / "demo-site.caddy"
        self.assertTrue(fragment.is_file())
        content = fragment.read_text(encoding="utf-8")
        self.assertIn("# managed-by: workspace-service demo-site", content)
        self.assertIn(f"reverse_proxy 127.0.0.1:{port}", content)

        self.assertEqual(self.run_cli("exists", "demo-site", check=False).returncode, 0)
        listed = json.loads(self.run_cli("list", "--json").stdout)
        self.assertEqual([r["name"] for r in listed], ["demo-site"])
        st = json.loads(self.run_cli("status", "demo-site", "--json").stdout)
        self.assertTrue(st["up"])

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as resp_obj:
            resp = resp_obj.read().decode("utf-8", errors="replace")
        self.assertIn("hello-ws-service", resp)
        time.sleep(0.2)
        logs = self.run_cli("logs", "demo-site", "-n", "20").stdout
        self.assertIn("GET /", logs)

        # stop persists across supervisor restart via `down` file.
        self.run_cli("stop", "demo-site")
        self.assertEqual(json.loads(self.run_cli("status", "demo-site", "--json").stdout)["state"], "down")
        self._stop_svscan()
        self._start_svscan()
        time.sleep(0.3)
        self.assertEqual(json.loads(self.run_cli("status", "demo-site", "--json").stdout)["state"], "down")

        # start and restart recover cleanly.
        self.run_cli("start", "demo-site")
        self.assertEqual(json.loads(self.run_cli("status", "demo-site", "--json").stdout)["state"], "up")
        old_pid = json.loads(self.run_cli("status", "demo-site", "--json").stdout)["pid"]
        self.run_cli("restart", "demo-site")
        new_pid = json.loads(self.run_cli("status", "demo-site", "--json").stdout)["pid"]
        self.assertNotEqual(old_pid, new_pid)

        if shutil.which("skate"):
            ledger_list = subprocess.run(
                [str(self.bin_dir / "ledger"), "list"],
                text=True,
                capture_output=True,
                env=self.env,
                check=True,
            ).stdout
            self.assertIn("service:demo-site", ledger_list)
            clean = subprocess.run(
                [str(self.bin_dir / "ledger"), "clean"],
                text=True,
                capture_output=True,
                env=self.env,
            )
            self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
            self.assertEqual(self.run_cli("exists", "demo-site", check=False).returncode, 1)
            self.assertFalse(fragment.exists())
        else:
            self.run_cli("rm", "demo-site")
            self.assertEqual(self.run_cli("exists", "demo-site", check=False).returncode, 1)
            self.assertFalse(fragment.exists())

        self.run_cli("rm", "--missing-ok", "demo-site")

    def test_direct_rm_stops_running_children_releases_ledger_and_protects_unmanaged_caddy(self) -> None:
        port = free_port()
        child_pid_file = self.workdir / "direct-rm-child.pid"
        self.run_cli(
            "up",
            "direct-rm",
            "--cwd",
            str(self.workdir),
            "--port",
            str(port),
            "--caddy",
            "--",
            "/bin/sh",
            "-c",
            f"sleep 300 & echo $! > {child_pid_file}; exec {sys.executable} -m http.server {port} --bind 127.0.0.1",
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not child_pid_file.is_file():
            time.sleep(0.05)
        child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
        os.kill(child_pid, 0)

        # Replace managed fragment with an unmanaged hand-written one: rm must NOT delete it.
        fragment = self.caddy_dir / "direct-rm.caddy"
        fragment.write_text("http://direct-rm.{$HOSTNAME} {\n\trespond \"manual\"\n}\n", encoding="utf-8")

        # Direct rm (without prior stop) must kill running child, preserve unmanaged fragment, and release ledger.
        self.run_cli("rm", "direct-rm")
        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)
        self.assertTrue(fragment.is_file())
        self.assertIn('respond "manual"', fragment.read_text(encoding="utf-8"))
        if shutil.which("skate"):
            ledger_list = subprocess.run(
                [str(self.bin_dir / "ledger"), "list"],
                text=True,
                capture_output=True,
                env=self.env,
                check=True,
            ).stdout
            self.assertNotIn("service:direct-rm", ledger_list)

    def test_finish_kills_orphan_children_after_main_exits(self) -> None:
        port = free_port()
        orphan_pid_file = self.workdir / "orphan.pid"
        self.run_cli(
            "up",
            "orphan-test",
            "--cwd",
            str(self.workdir),
            "--port",
            str(port),
            "--no-ledger",
            "--",
            "/bin/sh",
            "-c",
            f"{sys.executable} -m http.server {port} --bind 127.0.0.1 & echo $! > {orphan_pid_file}; sleep 1; exit 1",
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not orphan_pid_file.is_file():
            time.sleep(0.05)
        first_orphan = int(orphan_pid_file.read_text(encoding="utf-8").strip())
        # Wait for the main shell to exit after 1s; finish must kill the background http.server.
        time.sleep(1.5)
        self.run_cli("rm", "--no-ledger", "orphan-test")
        with self.assertRaises(ProcessLookupError):
            os.kill(first_orphan, 0)
        # Port must now be free.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)

    def test_occupied_port_refused_and_duplicate_caddy_host_rejected(self) -> None:
        # Hold a port with an unrelated listener.
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        self.addCleanup(blocker.close)
        busy_port = blocker.getsockname()[1]

        res = self.run_cli(
            "up",
            "busy-svc",
            "--cwd",
            str(self.workdir),
            "--port",
            str(busy_port),
            "--no-ledger",
            "--",
            "sleep",
            "30",
            check=False,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("already in use", res.stderr)
        self.assertEqual(self.run_cli("exists", "busy-svc", check=False).returncode, 1)

        # Duplicate host in a differently named fragment must fail via caddy adapt.
        if shutil.which("caddy"):
            (self.caddy_dir / "multi-host.caddy").write_text(
                "http://dup-host.{$HOSTNAME} {\n\treverse_proxy 127.0.0.1:19999\n}\n",
                encoding="utf-8",
            )
            p2 = free_port()
            dup = self.run_cli(
                "up",
                "dup-host",
                "--cwd",
                str(self.workdir),
                "--port",
                str(p2),
                "--caddy",
                "--no-ledger",
                "--",
                sys.executable,
                "-m",
                "http.server",
                str(p2),
                "--bind",
                "127.0.0.1",
                check=False,
            )
            self.assertEqual(dup.returncode, 1)
            self.assertIn("Caddy rejected", dup.stderr)
            self.assertFalse((self.caddy_dir / "dup-host.caddy").exists())
            self.assertEqual(self.run_cli("exists", "dup-host", check=False).returncode, 1)

    def test_caddy_route_failure_rolls_back_and_slow_route_succeeds(self) -> None:
        # Route that never becomes ready rolls back cleanly.
        self.ignore_hosts.add("never-routed")
        p1 = free_port()
        res = self.run_cli(
            "up",
            "never-routed",
            "--cwd",
            str(self.workdir),
            "--port",
            str(p1),
            "--caddy",
            "--wait",
            "1",
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(p1),
            "--bind",
            "127.0.0.1",
            check=False,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("did not become ready", res.stderr)
        self.assertFalse((self.caddy_dir / "never-routed.caddy").exists())
        self.assertEqual(self.run_cli("exists", "never-routed", check=False).returncode, 1)

        # Route whose / takes 1.3s (> 1s) must succeed instead of timing out per request.
        self.delay_hosts["slow-app"] = 1.3
        p2 = free_port()
        ok = self.run_cli(
            "up",
            "slow-app",
            "--cwd",
            str(self.workdir),
            "--port",
            str(p2),
            "--caddy",
            "--wait",
            "5",
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(p2),
            "--bind",
            "127.0.0.1",
        )
        self.assertEqual(ok.returncode, 0)
        self.run_cli("rm", "--no-ledger", "slow-app")

    def test_orphaned_caddy_fragment_after_rebuild_and_failed_start_logs(self) -> None:
        # Simulate container rebuild: service dir gone, managed Caddy fragment still on disk,
        # and a non-UTF-8 hand-written fragment must not break scanning.
        non_utf8 = self.caddy_dir / "latin1.caddy"
        non_utf8.write_bytes(b"# caf\xe9\n")
        orphan_frag = self.caddy_dir / "rebuilt-site.caddy"
        orphan_frag.write_text(
            "# managed-by: workspace-service rebuilt-site\n"
            "http://rebuilt-site.{$HOSTNAME} {\n\treverse_proxy 127.0.0.1:45555\n}\n",
            encoding="utf-8",
        )
        self.assertEqual(self.run_cli("exists", "rebuilt-site", check=False).returncode, 0)
        self.run_cli("rm", "--no-ledger", "rebuilt-site")
        self.assertFalse(orphan_frag.exists())
        self.assertEqual(self.run_cli("exists", "rebuilt-site", check=False).returncode, 1)
        non_utf8.unlink()

        # Failed start and failed restart both stop the service, keep it down, and print log tail.
        flag = self.workdir / "allow-run"
        flag.write_text("ok", encoding="utf-8")
        self.run_cli(
            "up",
            "flaky",
            "--cwd",
            str(self.workdir),
            "--no-ledger",
            "--",
            "/bin/sh",
            "-c",
            f"if [ ! -f {flag} ]; then echo missing-config-flag; exit 1; fi; exec sleep 60",
        )
        self.run_cli("stop", "flaky")
        flag.unlink()
        failed_start = self.run_cli("start", "flaky", "--wait", "1", check=False)
        self.assertEqual(failed_start.returncode, 1)
        self.assertIn("missing-config-flag", failed_start.stderr)
        self.assertEqual(json.loads(self.run_cli("status", "flaky", "--json").stdout)["state"], "down")
        self.assertTrue((self.scandir / "flaky" / "down").is_file())

        flag.write_text("ok", encoding="utf-8")
        self.run_cli("start", "flaky")
        flag.unlink()
        failed_restart = self.run_cli("restart", "flaky", "--wait", "1", check=False)
        self.assertEqual(failed_restart.returncode, 1)
        self.assertIn("missing-config-flag", failed_restart.stderr)
        self.assertEqual(json.loads(self.run_cli("status", "flaky", "--json").stdout)["state"], "down")
        self.assertTrue((self.scandir / "flaky" / "down").is_file())
        self.run_cli("rm", "--no-ledger", "flaky")

        # Occupied port refused by both start and restart (and restart writes `down` even if absent).
        p_busy = free_port()
        self.run_cli(
            "up",
            "port-svc",
            "--cwd",
            str(self.workdir),
            "--port",
            str(p_busy),
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(p_busy),
            "--bind",
            "127.0.0.1",
        )
        self.run_cli("stop", "port-svc")
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", p_busy))
        blocker.listen(1)
        try:
            start_busy = self.run_cli("start", "port-svc", check=False)
            self.assertEqual(start_busy.returncode, 1)
            self.assertIn("already in use", start_busy.stderr)
            (self.scandir / "port-svc" / "down").unlink(missing_ok=True)
            restart_busy = self.run_cli("restart", "port-svc", check=False)
            self.assertEqual(restart_busy.returncode, 1)
            self.assertIn("already in use", restart_busy.stderr)
            self.assertTrue((self.scandir / "port-svc" / "down").is_file())
        finally:
            blocker.close()
        self.run_cli("rm", "--no-ledger", "port-svc")

    def test_replace_preserves_on_preflight_refusal_switches_ledger_and_validates(self) -> None:
        # Start service in thread A, verify unmanaged collision during --replace preserves old service.
        env_a = self.env.copy()
        env_a["LEDGER_DB"] = "thread-a"
        env_a["T3CODE_THREAD_ID"] = "thread-a"
        env_b = self.env.copy()
        env_b["LEDGER_DB"] = "thread-b"
        env_b["T3CODE_THREAD_ID"] = "thread-b"

        self.run_cli("up", "worker", "--cwd", str(self.workdir), "--", "sleep", "60", env=env_a)
        taken = self.caddy_dir / "taken.caddy"
        taken.write_text("http://taken.{$HOSTNAME} {\n\trespond \"manual\"\n}\n", encoding="utf-8")
        p_free = free_port()
        refused = self.run_cli(
            "up",
            "worker",
            "--replace",
            "--cwd",
            str(self.workdir),
            "--port",
            str(p_free),
            "--subdomain",
            "taken",
            "--",
            "sleep",
            "60",
            check=False,
            env=env_a,
        )
        self.assertEqual(refused.returncode, 1)
        self.assertIn("not managed by workspace-service", refused.stderr)
        self.assertTrue(json.loads(self.run_cli("status", "worker", "--json", env=env_a).stdout)["up"])

        # Duplicate name without --replace is refused.
        dup = self.run_cli("up", "worker", "--cwd", str(self.workdir), "--", "sleep", "60", check=False, env=env_a)
        self.assertEqual(dup.returncode, 1)
        self.assertIn("already exists", dup.stderr)

        # Replacing from thread B releases thread A's ledger entry and passes --env to the service.
        env_out = self.workdir / "env.out"
        replaced = self.run_cli(
            "up",
            "worker",
            "--replace",
            "--cwd",
            str(self.workdir),
            "-e",
            "SAMPLE_VAR=hello-env",
            "--json",
            "--",
            "/bin/sh",
            "-c",
            f'printf "%s" "$SAMPLE_VAR" > {env_out}; exec sleep 60',
            env=env_b,
        )
        self.assertEqual(json.loads(replaced.stdout)["env_keys"], ["SAMPLE_VAR"])
        self.assertEqual(env_out.read_text(encoding="utf-8"), "hello-env")
        if shutil.which("skate"):
            subprocess.run([str(self.bin_dir / "ledger"), "clean"], env=env_a, check=True, capture_output=True)
            self.assertEqual(self.run_cli("exists", "worker", check=False, env=env_b).returncode, 0)

            # --replace --no-ledger also releases thread B's ledger entry so B's clean keeps the service.
            self.run_cli("up", "worker", "--replace", "--no-ledger", "--cwd", str(self.workdir), "--", "sleep", "60", env=env_b)
            subprocess.run([str(self.bin_dir / "ledger"), "clean"], env=env_b, check=True, capture_output=True)
            self.assertEqual(self.run_cli("exists", "worker", check=False, env=env_b).returncode, 0)
        self.run_cli("rm", "--no-ledger", "worker", env=env_b)

        # Reusing a name after simulated rebuild releases the stale owner's ledger entry.
        if shutil.which("skate"):
            self.run_cli("up", "reused", "--cwd", str(self.workdir), "--", "sleep", "60", env=env_a)
            # Clear state dir (simulating rebuild) while leaving thread A's ledger entry intact.
            self._stop_svscan()
            shutil.rmtree(self.scandir / "reused")
            self._start_svscan()
            self.run_cli("up", "reused", "--cwd", str(self.workdir), "--", "sleep", "60", env=env_b)
            subprocess.run([str(self.bin_dir / "ledger"), "clean"], env=env_a, check=True, capture_output=True)
            self.assertEqual(self.run_cli("exists", "reused", check=False, env=env_b).returncode, 0)
            self.run_cli("rm", "reused", env=env_b)

        # --replace reuses the service's own port, both with and without an earlier --port, and --subdomain works.
        p_same = free_port()
        self.run_cli(
            "up",
            "sameport",
            "--cwd",
            str(self.workdir),
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(p_same),
            "--bind",
            "127.0.0.1",
        )
        # Wait briefly until the un-ported server is actually listening on p_same.
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", p_same), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        rec_sub = json.loads(
            self.run_cli(
                "up",
                "sameport",
                "--replace",
                "--cwd",
                str(self.workdir),
                "--port",
                str(p_same),
                "--subdomain",
                "custom-sub",
                "--no-ledger",
                "--json",
                "--",
                sys.executable,
                "-m",
                "http.server",
                str(p_same),
                "--bind",
                "127.0.0.1",
            ).stdout
        )
        self.assertEqual(rec_sub["url"], f"https://custom-sub.{self.hostname}")
        # Second same-port replace (now with recorded port).
        self.run_cli(
            "up",
            "sameport",
            "--replace",
            "--cwd",
            str(self.workdir),
            "--port",
            str(p_same),
            "--subdomain",
            "custom-sub",
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(p_same),
            "--bind",
            "127.0.0.1",
        )
        self.run_cli("rm", "--no-ledger", "sameport")

        # --replace --port P when old un-ported service is running and an unrelated process holds P
        # must refuse and restore the old running service.
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        try:
            other_port = blocker.getsockname()[1]
            self.run_cli("up", "keep-alive", "--cwd", str(self.workdir), "--no-ledger", "--", "sleep", "60")
            refused_port = self.run_cli(
                "up",
                "keep-alive",
                "--replace",
                "--cwd",
                str(self.workdir),
                "--port",
                str(other_port),
                "--no-ledger",
                "--",
                "sleep",
                "60",
                check=False,
            )
            self.assertEqual(refused_port.returncode, 1)
            self.assertIn("already in use", refused_port.stderr)
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if json.loads(self.run_cli("status", "keep-alive", "--json").stdout)["up"]:
                    break
                time.sleep(0.05)
            self.assertTrue(json.loads(self.run_cli("status", "keep-alive", "--json").stdout)["up"])
        finally:
            blocker.close()
        self.run_cli("rm", "--no-ledger", "keep-alive")

        # Deterministic rename-collision test: a competing `up` completes right before os.rename;
        # the loser must exit 1 with `already exists` and leave the winner running.
        wrapper = (
            "import importlib.machinery, importlib.util, os, subprocess, sys\n"
            "loader = importlib.machinery.SourceFileLoader('ws', sys.argv[1])\n"
            "spec = importlib.util.spec_from_loader('ws', loader)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "loader.exec_module(mod)\n"
            "real_rename = os.rename\n"
            "fired = False\n"
            "def racing_rename(src, dst):\n"
            "    global fired\n"
            "    if not fired:\n"
            "        fired = True\n"
            "        subprocess.run([sys.argv[1], 'up', 'race-svc', '--cwd', sys.argv[2], '--no-ledger', '--', 'sleep', '60'], check=True)\n"
            "    return real_rename(src, dst)\n"
            "os.rename = racing_rename\n"
            "raise SystemExit(mod.main(['up', 'race-svc', '--cwd', sys.argv[2], '--no-ledger', '--', 'sleep', '60']))\n"
        )
        race_res = subprocess.run(
            [sys.executable, "-c", wrapper, str(self.bin_dir / "workspace-service"), str(self.workdir)],
            env=self.env,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(race_res.returncode, 1)
        self.assertIn("already exists", race_res.stderr)
        self.assertTrue(json.loads(self.run_cli("status", "race-svc", "--json").stdout)["up"])
        self.run_cli("rm", "--no-ledger", "race-svc")

        # SIGTERM during up rolls back cleanly and prints diagnostic logs.
        p_unused = free_port()
        with subprocess.Popen(
            [
                str(self.bin_dir / "workspace-service"),
                "up",
                "interrupted",
                "--cwd",
                str(self.workdir),
                "--port",
                str(p_unused),
                "--wait",
                "10",
                "--",
                "/bin/sh",
                "-c",
                "echo waiting-before-sigterm; exec sleep 60",
            ],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as proc:
            time.sleep(0.6)
            proc.send_signal(signal.SIGTERM)
            _, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 143)
            self.assertIn("interrupted and rolled back", err)
            self.assertIn("waiting-before-sigterm", err)
        self.assertEqual(self.run_cli("exists", "interrupted", check=False).returncode, 1)

        # Name validation rejects trailing newline and traversal; --caddy requires --port.
        self.assertEqual(self.run_cli("exists", "foo\n", check=False).returncode, 2)
        self.assertEqual(self.run_cli("exists", "../evil", check=False).returncode, 2)
        self.assertEqual(self.run_cli("up", "noports", "--caddy", "--", "sleep", "5", check=False).returncode, 2)

        # Immediate crash rolls back cleanly and prints log output.
        crashed = self.run_cli(
            "up",
            "crasher",
            "--cwd",
            str(self.workdir),
            "--wait",
            "1",
            "--no-ledger",
            "--",
            "/bin/sh",
            "-c",
            "echo boom-startup-error; exit 1",
            check=False,
        )
        self.assertEqual(crashed.returncode, 1)
        self.assertIn("boom-startup-error", crashed.stderr)
        self.assertEqual(self.run_cli("exists", "crasher", check=False).returncode, 1)


if __name__ == "__main__":
    unittest.main()
