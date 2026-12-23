"""Three independent HTTP sessions, measured wall time/resources, explicit execution profile.

Scripted mode only drives an isolated test-injected app. Production mode needs
--allow-models and LR_VALIDATION_PASSWORD; it never auto-approves business decisions.
Round-robin completes one session's case before starting the next; parallel is
the compatible stronger three-session stress profile. Neither changes the deadline.
The cycle budget is checked at polling boundaries, starting after creation returns;
it includes queueing and human/export work but does not interrupt an in-flight HTTP
request or the review/export branch. A completed cycle can exceed that budget.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx


def stamp():
    return datetime.now(UTC).isoformat()


async def checked(client, method, path, **kwargs):
    response = await client.request(method, path, **kwargs)
    if not response.is_success:
        code = response.json().get("detail", {}).get("code")
        raise RuntimeError(f"HTTP {response.status_code}: {code}")
    return response


async def confirm(client, root, item, headers):
    return await checked(
        client,
        "POST",
        f"{root}/confirmations/{item['id']}",
        headers=headers,
        json={
            "approved": True,
            "reviewer": "脚本测试审核员",
            "feedback": "仅验证本地接口闭环，不代表真实审核",
            "args_sha": item["args_sha"],
            "resource_version": item["resource_version"],
        },
    )


SCRIPTED_TIMEOUT_SECONDS = 90


class CycleFailure(Exception):
    def __init__(self, run_id, original, cleanup):
        super().__init__(str(original))
        self.run_id = run_id
        self.error_type = type(original).__name__
        self.cleanup = cleanup


async def cleanup_scripted_run(client, headers, rid):
    """Use the same session; never guess another owner's cookie or reset an active run."""
    result = {"attempted": True, "ok": False, "execution_stopped": False, "reset": False, "errors": []}
    root = "/api/v2/runs/" + rid

    def failed(stage, exc):
        result["errors"].append({"stage": stage, "error_type": type(exc).__name__, "message": str(exc)[:200]})

    try:
        await checked(client, "POST", root + "/cancel", headers=headers)
    except Exception as exc:
        failed("cancel", exc)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            detail = (await checked(client, "GET", root)).json()
            if detail["run"].get("execution_active") is False:
                result["execution_stopped"] = True
                break
        except Exception as exc:
            failed("wait_for_exit", exc)
            break
        await asyncio.sleep(0.1)
    if not result["execution_stopped"]:
        failed("wait_for_exit", TimeoutError("execution did not stop; reset not attempted"))
    else:
        try:
            await checked(client, "POST", root + "/reset", headers=headers, json={})
            result["reset"] = True
        except Exception as exc:
            failed("reset", exc)
    result["ok"] = result["reset"] and not result["errors"]
    return result


async def cycle(client, headers, *, scripted, existing_run=None):
    rid = existing_run
    try:
        if rid is None:
            created = (
                await checked(
                    client,
                    "POST",
                    "/api/v2/runs",
                    headers=headers,
                    json={"sample_id": "dev-001", "review_date": "2026-09-10", "mode": "team"},
                )
            ).json()
            rid = created["id"]
        return await observe_cycle(client, headers, scripted=scripted, rid=rid)
    except Exception as exc:
        cleanup = {"attempted": False, "reason": "real_profile_observation_only" if not scripted else "unknown_run_id"}
        if scripted and rid is not None:
            cleanup = await cleanup_scripted_run(client, headers, rid)
        raise CycleFailure(rid, exc, cleanup) from exc


async def observe_cycle(client, headers, *, scripted, rid):
    root = "/api/v2/runs/" + rid
    start, cursor, decisions, observed = time.monotonic(), 0, 0, set()
    while time.monotonic() - start < (SCRIPTED_TIMEOUT_SECONDS if scripted else 900):
        detail = (await checked(client, "GET", root)).json()
        run = detail["run"]
        assert run["execution"] == ("test_injected" if scripted else "real_sdk")
        stream = await checked(client, "GET", root + f"/events?after={cursor}&once=true")
        for line in stream.text.splitlines():
            if line.startswith("id: "):
                eid = int(line[4:])
                assert eid > cursor and eid not in observed
                cursor = eid
                observed.add(eid)
        if run["status"] in {"failed", "cancelled"}:
            raise RuntimeError("run_" + run["status"])
        if not scripted:
            return {
                "run_id": rid,
                "status": run["status"],
                "events": len(observed),
                "model_executed": run.get("model_executed"),
                "tokens_in": run.get("tokens_in"),
                "tokens_out": run.get("tokens_out"),
                "usage_status": run.get("usage_status"),
            }
        if run["status"] == "awaiting_human":
            findings = (await checked(client, "GET", root + "/findings")).json()["items"]
            pending = [item for item in findings if item["status"] == "needs_human"]
            for finding in pending:
                item = (
                    await checked(
                        client,
                        "POST",
                        root + "/actions",
                        headers=headers,
                        json={
                            "tool": "decision_record",
                            "arguments": {
                                "finding_id": finding["finding_id"],
                                "action": "REQUEST_DOCS",
                                "comment": "synthetic 脚本审核员要求补充未知项证据",
                                "promote_to_policy": False,
                            },
                        },
                    )
                ).json()
                await confirm(client, root, item, headers)
                decisions += 1
            if run["execution_active"]:
                await asyncio.sleep(0.5)
                continue
            if detail["case"]["case"]["pending_count"]:
                raise RuntimeError("unresolved_queue")
            report = (await checked(client, "GET", root + "/report")).json()
            assert report["available"]
            docs = (await checked(client, "GET", root + "/documents")).json()["items"]
            page = (await checked(client, "GET", root + f"/documents/{docs[0]['id']}/pages/1")).json()
            await checked(client, "GET", page["image_url"])
            item = (
                await checked(
                    client,
                    "POST",
                    root + "/actions",
                    headers=headers,
                    json={"tool": "report_finalize", "arguments": {}},
                )
            ).json()
            await confirm(client, root, item, headers)
            report = (await checked(client, "GET", root + "/report")).json()
            assert report["status"] == "finalized"
            await checked(client, "GET", report["html_url"])
            await checked(client, "GET", report["markdown_url"])
            await checked(client, "GET", root + "/replay")
            await checked(client, "POST", root + "/reset", headers=headers, json={})
            return {
                "run_id": rid,
                "status": "finalized_then_reset",
                "events": len(observed),
                "scripted_decisions": decisions,
                "seconds": round(time.monotonic() - start, 3),
            }
        await asyncio.sleep(0.25)
    raise TimeoutError("full review/decision/export/reset cycle did not complete within the time budget")


def resource(pid):
    if pid is None:
        return {"observed": False}
    output = subprocess.check_output(["ps", "-p", str(pid), "-o", "pid=,rss=,%cpu="], text=True).split()
    return {"observed": True, "pid": int(output[0]), "rss_kib": int(output[1]), "cpu_percent": float(output[2])}


async def measure(url, out, *, duration_s, interval_s, scripted, pid=None, password=None, schedule="parallel"):
    if schedule not in {"parallel", "round-robin"}:
        raise ValueError("schedule must be parallel or round-robin")
    out.mkdir(parents=True, exist_ok=False)
    clients = [httpx.AsyncClient(base_url=url, timeout=30, trust_env=False) for _ in range(3)]
    began, started = time.monotonic(), stamp()
    records, failures, resources = [], [], []
    try:
        health = (await checked(clients[0], "GET", "/api/v2/health")).json()
        assert health["runtime"] == ("test_injected" if scripted else "real_sdk")
        if not scripted and not health["models_configured"]:
            raise RuntimeError("models_not_configured")
        headers = []
        for client in clients:
            data = (await checked(client, "POST", "/api/v2/session", json={"password": password})).json()
            headers.append({"X-CSRF-Token": data["csrf_token"]})
        iteration = 0
        observed_runs = [None, None, None]
        while time.monotonic() - began < duration_s:
            iteration += 1
            if schedule == "parallel":
                results = await asyncio.gather(
                    *(
                        cycle(c, h, scripted=scripted, existing_run=observed_runs[i])
                        for i, (c, h) in enumerate(zip(clients, headers, strict=True))
                    ),
                    return_exceptions=True,
                )
            else:
                results = []
                for i, (client, header) in enumerate(zip(clients, headers, strict=True)):
                    try:
                        result = await cycle(client, header, scripted=scripted, existing_run=observed_runs[i])
                    except Exception as exc:
                        results.append(exc)
                        if not scripted:
                            break  # Never start another chargeable run after an uncertain failure.
                    else:
                        results.append(result)
            for index, result in enumerate(results):
                entry = {"at": stamp(), "session": index + 1, "iteration": iteration}
                if isinstance(result, BaseException):
                    entry.update(
                        error_type=getattr(result, "error_type", type(result).__name__),
                        message=str(result)[:200],
                        run_id=getattr(result, "run_id", observed_runs[index]),
                        cleanup=getattr(result, "cleanup", {"attempted": False, "reason": "failure_outside_cycle"}),
                    )
                    failures.append(entry)
                else:
                    entry.update(result)
                    if not scripted:
                        observed_runs[index] = result["run_id"]
                records.append(entry)
                with (out / "requests.jsonl").open("a") as file:
                    file.write(json.dumps(entry, ensure_ascii=False) + "\n")
            resources.append({"at": stamp(), **resource(pid)})
            with (out / "resources.jsonl").open("a") as stream:
                stream.write(json.dumps(resources[-1]) + "\n")
            if failures and not scripted:
                break  # Do not start another chargeable run after an uncertain failure.
            (out / "progress.json").write_text(
                json.dumps(
                    {
                        "elapsed_seconds": time.monotonic() - began,
                        "cycles": len(records),
                        "schedule": schedule,
                        "failures": len(failures),
                        "resource": resources[-1],
                    },
                    indent=2,
                )
            )
            remaining = duration_s - (time.monotonic() - began)
            if remaining > 0:
                await asyncio.sleep(min(interval_s, remaining))
        result = {
            "profile": "scripted_real_backend_http" if scripted else "real_sdk_http_observation",
            "schedule": schedule,
            "started_at": started,
            "ended_at": stamp(),
            "duration_seconds": round(time.monotonic() - began, 3),
            "requested_seconds": duration_s,
            "cycle_timeout_seconds": SCRIPTED_TIMEOUT_SECONDS if scripted else 900,
            "sessions": 3,
            "cycles": len(records),
            "failures": failures,
            "status": "failed" if failures else "passed" if scripted else "observation_only",
            "model_executed": False if scripted else None,
            "resources": resources,
            "max_rss_kib": max((r.get("rss_kib", 0) for r in resources), default=0),
            "limitations": (
                ["HTTP脚本会话不是三位真人。", "模型未运行；不替代真实模型稳定性验收。"]
                if scripted
                else ["真实模式只观测、不自动批准；人工待办需真实审核员完成，未完成不计端到端通过。"]
            )
            + [
                "round-robin为三独立会话逐案轮流完整操作；parallel为三会话同时提交的并发压测。",
                "cycle_timeout_seconds是建案返回后的轮询截止预算，包含排队；"
                "单次HTTP请求或已进入的人审/导出分支可能跨过预算，不是严格硬中断。",
            ],
        }
        (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return result
    finally:
        await asyncio.gather(*(client.aclose() for client in clients))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--minutes", type=float, default=40)
    parser.add_argument("--interval", type=float, default=60)
    parser.add_argument("--profile", choices=["scripted", "real"], default="scripted")
    parser.add_argument("--schedule", choices=["parallel", "round-robin"], default="parallel")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--allow-models", action="store_true")
    args = parser.parse_args()
    if args.minutes <= 0 or args.interval <= 0 or (args.profile == "real" and not args.allow_models):
        parser.error("需要正数时长；真实模式必须显式--allow-models")
    password = "synthetic-browser-validation" if args.profile == "scripted" else os.environ["LR_VALIDATION_PASSWORD"]
    result = asyncio.run(
        measure(
            args.url,
            args.out,
            duration_s=args.minutes * 60,
            interval_s=args.interval,
            scripted=args.profile == "scripted",
            pid=args.pid,
            password=password,
            schedule=args.schedule,
        )
    )
    print(json.dumps({key: result[key] for key in ("status", "duration_seconds", "cycles")}, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
