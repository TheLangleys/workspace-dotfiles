"""Integration tests for dot_local/bin/executable_workspace-service."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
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

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        host = (self.headers.get("Host") or "").split(":", 1)[0]
        suffix = f".{self.hostname}"
        if host.endswith(suffix):
            sub = host[: -len(suffix)]
            if (self.caddy_dir / f"{sub}.caddy").is_file():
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

        self.svscan = subprocess.Popen(
            [str(S6_SVSCAN), "--", str(self.scandir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._stop_svscan)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if (self.scandir / ".s6-svscan" / "control").exists():
                break
            time.sleep(0.05)
        self.assertTrue((self.scandir / ".s6-svscan" / "control").exists(), "s6-svscan failed to start")

        # Start mock local Caddy HTTP listener.
        caddy_dir = self.caddy_dir
        hostname = self.hostname

        class Handler(_MockCaddyHandler):
            pass

        Handler.caddy_dir = caddy_dir
        Handler.hostname = hostname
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
                "WORKSPACE_SERVICES_HOSTNAME": self.hostname,
                "WORKSPACE_SERVICES_CADDY_CHECK_URL": f"http://127.0.0.1:{self.mock_caddy_port}/",
                "SKATE_STORE": str(self.root / "skate"),
                "LEDGER_DB": "test-thread-1",
                "T3CODE_THREAD_ID": "test-thread-1",
            }
        )

    def _stop_svscan(self) -> None:
        if self.svscan.poll() is None:
            self.svscan.terminate()
            try:
                self.svscan.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.svscan.kill()
                self.svscan.wait(timeout=5)

    def run_cli(self, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            [str(self.bin_dir / "workspace-service"), *args],
            text=True,
            capture_output=True,
            timeout=20,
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

        # exists returns 0 while present.
        self.assertEqual(self.run_cli("exists", "demo-site", check=False).returncode, 0)

        # list and status show the service.
        listed = json.loads(self.run_cli("list", "--json").stdout)
        self.assertEqual([r["name"] for r in listed], ["demo-site"])
        st = json.loads(self.run_cli("status", "demo-site", "--json").stdout)
        self.assertTrue(st["up"])

        # Trigger one request so http.server writes to stdout/stderr -> s6-log.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as resp_obj:
            resp = resp_obj.read().decode("utf-8", errors="replace")
        self.assertIn("hello-ws-service", resp)
        time.sleep(0.2)
        logs = self.run_cli("logs", "demo-site", "-n", "20").stdout
        self.assertIn("GET /", logs)

        # stop, start, restart all work cleanly.
        self.run_cli("stop", "demo-site")
        self.assertEqual(json.loads(self.run_cli("status", "demo-site", "--json").stdout)["state"], "down")
        self.run_cli("start", "demo-site")
        self.assertEqual(json.loads(self.run_cli("status", "demo-site", "--json").stdout)["state"], "up")
        old_pid = json.loads(self.run_cli("status", "demo-site", "--json").stdout)["pid"]
        self.run_cli("restart", "demo-site")
        new_pid = json.loads(self.run_cli("status", "demo-site", "--json").stdout)["pid"]
        self.assertNotEqual(old_pid, new_pid)

        # Ledger recorded the entry, and `ledger clean` removes service + Caddy fragment!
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

        # rm --missing-ok is idempotent.
        self.run_cli("rm", "--missing-ok", "demo-site")

    def test_process_group_children_killed_on_stop_and_rm(self) -> None:
        child_pid_file = self.workdir / "child.pid"
        res = self.run_cli(
            "up",
            "tree-svc",
            "--cwd",
            str(self.workdir),
            "--no-ledger",
            "--json",
            "--",
            "/bin/sh",
            "-c",
            f"sleep 300 & echo $! > {child_pid_file}; wait",
        )
        rec = json.loads(res.stdout)
        self.assertTrue(rec["up"])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not child_pid_file.is_file():
            time.sleep(0.05)
        child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
        os.kill(child_pid, 0)  # child is alive

        self.run_cli("stop", "tree-svc")
        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)

        self.run_cli("rm", "--no-ledger", "tree-svc")
        self.assertEqual(self.run_cli("exists", "tree-svc", check=False).returncode, 1)

    def test_refuses_unmanaged_caddy_collision_and_rolls_back_crash(self) -> None:
        # Unmanaged Caddy fragment must not be overwritten.
        unmanaged = self.caddy_dir / "taken.caddy"
        unmanaged.write_text("http://taken.{$HOSTNAME} {\n\trespond \"manual\"\n}\n", encoding="utf-8")
        port = free_port()
        proc = self.run_cli(
            "up",
            "taken",
            "--cwd",
            str(self.workdir),
            "--port",
            str(port),
            "--caddy",
            "--no-ledger",
            "--",
            sys.executable,
            "-m",
            "http.server",
            str(port),
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not managed by workspace-service", proc.stderr)
        self.assertIn('respond "manual"', unmanaged.read_text(encoding="utf-8"))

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

    def test_replace_and_validation_errors(self) -> None:
        self.run_cli("up", "worker", "--cwd", str(self.workdir), "--no-ledger", "--", "sleep", "60")
        dup = self.run_cli("up", "worker", "--cwd", str(self.workdir), "--no-ledger", "--", "sleep", "60", check=False)
        self.assertEqual(dup.returncode, 1)
        self.assertIn("already exists", dup.stderr)

        replaced = self.run_cli(
            "up",
            "worker",
            "--replace",
            "--cwd",
            str(self.workdir),
            "-e",
            "SAMPLE_VAR=hello",
            "--no-ledger",
            "--json",
            "--",
            "sleep",
            "60",
        )
        rec = json.loads(replaced.stdout)
        self.assertEqual(rec["env_keys"], ["SAMPLE_VAR"])
        self.run_cli("rm", "--no-ledger", "worker")

        bad_name = self.run_cli("exists", "../evil", check=False)
        self.assertEqual(bad_name.returncode, 2)
        bad_caddy = self.run_cli("up", "noports", "--caddy", "--", "sleep", "5", check=False)
        self.assertEqual(bad_caddy.returncode, 2)


if __name__ == "__main__":
    unittest.main()
