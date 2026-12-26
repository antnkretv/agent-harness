"""environments.linux: reading a host over SSH with a forced command."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.modules.environments.extensions.conftest import COMMIT, KEY, SETTINGS, environment
from tests.modules.environments.test_serve import tool

KUBECTL = ["kubectl", "--kubeconfig", "/etc/kube"]
DOCKER = {"kind": "docker", "target": "web"}
POD = {"kind": "kubernetes", "target": "web-0"}


def unreachable(stand):
    return [line for line in stand.ah("doctor").lines() if "environments.linux/reachable" in line]


def test_host_is_asked_over_ssh_by_the_settings_of_its_environment(stand, host):
    stand.config({"environments": {"demo": environment(), "prod": environment("prod.example.com", user="other", port=2222)}})
    for name in ("demo", "prod"):
        assert host.read("stand_status", name)["exitCode"] == 0
    demo, prod = host.connections()
    assert (demo["host"], prod["host"]) == ("demo.example.com", "prod.example.com")
    options = " ".join(prod["options"])
    assert "-l other" in options and "-p 2222" in options
    assert "BatchMode=yes" in options and "StrictHostKeyChecking=yes" in options
    assert prod["key"] == f"{KEY}\n" and prod["mode"] == 0o600   # без перевода строки в конце ssh ключ не читает
    assert not Path(prod["path"]).exists()


def test_status_tells_about_the_host_its_workloads_and_backups(host):
    (host.root / "last-success").write_text("2026-12-26\n", encoding="utf-8")
    host.settings(**SETTINGS, backups={"directory": str(host.root), "marks": ["last-success", "last-copy"]})
    status = json.loads(host.read("stand_status")["output"])
    assert status == {"uptime": "uptime says", "memory": "free says", "disk": "df says", "services": "systemctl says"}
    workloads = json.loads(host.read("stand_status", section="workloads")["output"])
    assert workloads == {"containers": "docker says", "pods": {"app": "kubectl says", "jobs": "kubectl says"}}
    assert json.loads(host.read("stand_status", section="backup_status")["output"]) == {"last-success": "2026-12-26", "last-copy": None}


def test_source_that_fails_does_not_hide_the_others(stand, host):
    host.breaks("df")
    status = json.loads(host.read("stand_status")["output"])
    assert status["uptime"] == "uptime says" and "df is broken" in status["disk"]["error"]
    assert unreachable(stand) == []
    host.breaks("docker")
    workloads = json.loads(host.read("stand_status", section="workloads")["output"])
    assert "docker is broken" in workloads["containers"]["error"] and workloads["pods"]["jobs"] == "kubectl says"
    host.breaks("kubectl")
    nothing = host.read("stand_status", section="workloads")
    assert nothing["exitCode"] != 0 and "kubectl is broken" in nothing["output"]


def test_source_that_hangs_does_not_hide_the_others(host):
    host.hangs("docker")
    workloads = json.loads(host.read("stand_status", section="workloads")["output"])
    assert workloads["containers"]["error"] and workloads["pods"] == {"app": "kubectl says", "jobs": "kubectl says"}


def test_many_sources_that_answer_at_once_are_all_read(host):
    spaces = [f"app-{number}" for number in range(60)]
    host.settings(kubernetes={"command": ["kubectl"], "namespaces": spaces})
    workloads = json.loads(host.read("stand_status", section="workloads")["output"])
    assert workloads["pods"] == dict.fromkeys(spaces, "kubectl says")


@pytest.mark.parametrize(("args", "command"), [
    (DOCKER, ["docker", "logs", "--tail", "200", "--since", "1h", "web"]),
    ({**DOCKER, "lines": "5", "since": "30m"}, ["docker", "logs", "--tail", "5", "--since", "30m", "web"]),
    (POD, [*KUBECTL, "logs", "-n", "app", "web-0", "--tail", "200", "--since", "1h"]),
    ({**POD, "namespace": "jobs", "container": "main", "previous": "true"},
     [*KUBECTL, "logs", "-n", "jobs", "web-0", "--tail", "200", "--since", "1h", "-c", "main", "--previous"]),
])
def test_logs_are_read_from_docker_and_kubernetes(host, args, command):
    assert host.read("workload_logs", **args) == {"output": f"{command[0]} says", "exitCode": 0}
    assert host.commands() == [command]


@pytest.mark.parametrize(("name", "args"), [
    *(("workload_logs", {**DOCKER, **wrong}) for wrong in (
        {"target": "--follow"}, {"target": "web; id"}, {"target": "$(id)"}, {"target": "web\n"}, {"kind": "host"},
        {"lines": "0"}, {"lines": "10001"}, {"lines": "-1"}, {"since": "1h --follow"}, {"command": "id"})),
    *(("workload_logs", {**POD, **wrong}) for wrong in (
        {"namespace": "kube-system"}, {"namespace": "ap"}, {"container": "--all-containers"}, {"previous": "yes"})),
    ("stand_status", {"section": "uptime"}),
    ("repository_read", {"path": "../stand.json"}),
    ("repository_read", {"path": "/etc/passwd"}),
])
def test_host_refuses_what_is_not_reading_of_its_stand(host, name, args):
    host.settings(**SETTINGS, repository=host.repository({"README.md": b"# app\n"}))
    assert host.read(name, **args)["exitCode"] != 0
    assert host.commands() == []


def test_host_reads_only_what_its_owner_has_set(host):
    host.settings()
    for name, args in (("workload_logs", DOCKER), ("workload_logs", POD), ("repository_read", {}),
                       *(("stand_status", {"section": section}) for section in ("workloads", "backup_status"))):
        assert host.read(name, **args)["exitCode"] != 0
    assert host.commands() == []
    host.settings(kubernetes={"command": ["kubectl"], "namespaces": "app"})   # "ap" входит в строку, но не в список
    assert host.read("workload_logs", **POD, namespace="ap")["exitCode"] != 0
    assert host.commands() == []


@pytest.mark.parametrize("asked", ["", "id", "diagnostics", "diagnostics $(id)", "diagnostics W10=", "sh -c diagnostics "])
def test_forced_command_runs_only_the_dispatcher(stand, host, asked):
    done = subprocess.run([host.root / "entry.sh"], env={**stand.machine.env(), "SSH_ORIGINAL_COMMAND": asked},
                          capture_output=True, check=False)
    assert done.returncode != 0 and host.commands() == []


def test_request_is_not_a_command_for_the_shell_of_a_host_without_the_forced_command(stand, host):
    stand.config({"environments": {"demo": environment("open.example.com")}})
    mark = host.root / "mark"
    assert stand.call("exec", name="demo", tool="workload_logs", args={**DOCKER, "target": f"$(touch {mark}); touch {mark}"}).refused(3)
    assert not mark.exists()


def test_repository_is_the_snapshot_of_the_deployed_commit(host):
    host.settings(repository=host.repository({"README.md": b"# app\n", "src/a.py": b"a = 1\n", "src/": b"", "logo.png": b"\xff\x00"}))
    listed = json.loads(host.read("repository_read", prefix="src/")["output"])
    assert listed == {"commit": COMMIT, "paths": ["src/a.py"]}
    text, binary = (json.loads(host.read("repository_read", path=path)["output"]) for path in ("src/a.py", "logo.png"))
    assert text == {"commit": COMMIT, "path": "src/a.py", "encoding": "utf-8", "content": "a = 1\n"}
    assert binary["encoding"] == "base64" and binary["content"] == "/wA="


def test_long_answer_is_read_in_parts_without_secrets(stand, host):
    text = "x" * (24000 - len(KEY) // 2) + KEY + "y" * 30000 + "end"   # секрет на границе частей
    host.answer("docker", text)

    # Номер ответа известен только после него, а память живет вместе с сервером: разговор идет одним процессом.
    server = subprocess.Popen(stand.machine.command("environments", "serve", "demo"), cwd=stand.root, env=stand.machine.env(),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(method, params):
        server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n")
        server.stdin.flush()
        return json.loads(server.stdout.readline())["result"]

    try:
        parts, answer = [], ask(*tool("workload_logs", **DOCKER))
        while True:
            assert not answer["isError"]
            body, _, last = answer["content"][0]["text"].rpartition("\n")
            more = re.search(r"result_id=(\S+) offset=(\d+)", last)
            parts.append(body if more else answer["content"][0]["text"])
            if not more:
                break
            answer = ask(*tool("read_result", result_id=more[1], offset=more[2]))
        assert len(parts) > 1 and all(len(part) <= 24000 for part in parts)
        whole = "".join(parts)
        assert whole.startswith("xxx") and whole.endswith("yyyend") and whole.count("y") == 30000
        assert not any("abcd" in part or "efgh" in part for part in parts)
        assert ask(*tool("read_result", result_id="absent"))["isError"]
    finally:
        server.stdin.close()
        server.wait(30)
    assert host.commands() == [["docker", "logs", "--tail", "200", "--since", "1h", "web"]]


def test_key_of_the_host_is_hidden_in_every_answer(host):
    (host.root / "mark").write_text(KEY, encoding="utf-8")
    host.settings(backups={"directory": str(host.root), "marks": ["mark"]}, repository=host.repository({"key.pem": KEY.encode()}))
    for name, args in (("repository_read", {"path": "key.pem"}), ("stand_status", {"section": "backup_status"})):
        answer = host.read(name, **args)
        assert answer["exitCode"] == 0 and "abcdefgh" not in answer["output"]


def test_environment_of_another_extension_is_refused(stand, host):
    stand.config({"environments": {"demo": environment(), "site": {"use": "web"}}})
    for name in ("site", "absent"):
        assert stand.call("exec", name=name, tool="stand_status", args={}).refused(3)
    assert host.connections() == []


def test_doctor_names_the_environments_whose_host_does_not_answer(stand, host):
    assert unreachable(stand) == []
    stand.config({"environments": {"demo": environment(), "prod": environment("down.example.com"), "open": environment("open.example.com")}})
    lines = unreachable(stand)
    assert len(lines) == 2 and "prod" in lines[0] and "Connection refused" in lines[0] and "open" in lines[1]
    (host.root / "no-sudo").touch()
    assert any("demo" in line and "password is required" in line for line in unreachable(stand))
