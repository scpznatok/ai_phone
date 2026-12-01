"""Exercise loopback auth, joins, WebSocket snapshots and simultaneous writes."""

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time

import httpx
import psutil
import websockets


async def measure(total: int, port: int) -> dict:
    host = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(
        base_url=host, timeout=10, limits=httpx.Limits(max_connections=110)
    ) as http:
        for _ in range(80):
            try:
                if (await http.get("/health/ready")).is_success:
                    break
            except httpx.ConnectError:
                pass
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("Test server did not become ready")
        tokens = (await http.get("/api/test-fixture")).raise_for_status().json()["tokens"]

        def headers(i):
            return {
                "Cookie": f"ai_phone_session={tokens[i]}",
                "Origin": host,
                "X-Forwarded-For": f"192.0.2.{i + 1}",
            }

        async def post(i, url, body=None):
            start = time.perf_counter()
            result = await http.post(url, json=body, headers=headers(i))
            result.raise_for_status()
            return result.json(), (time.perf_counter() - start) * 1000

        rooms = []
        for start in range(0, total, 50):
            data, _ = await post(start, "/api/rooms", {"mode": "classic", "stages": 2, "capacity": 50})
            room = "/api/rooms/" + data["code"]
            players = range(start, min(start + 50, total))
            rooms.append((data["code"], room, players))
            for i in players:
                if i != start:
                    await post(i, room + "/join")
                    await post(i, room + "/action", {"kind": "ready"})

        connected, wrote, delivered = [], [], []
        room_ready = {code: asyncio.Barrier(len(players) + 1) for code, _, players in rooms}

        async def receive_phase(ws, phase):
            async with asyncio.timeout(15):
                while True:
                    snapshot = json.loads(await ws.recv())
                    if snapshot["phase"] == phase:
                        return snapshot

        async def player(i, code, room):
            begin = time.perf_counter()
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/ws/{code}",
                origin=host,
                additional_headers={"Cookie": headers(i)["Cookie"]},
            ) as ws:
                await receive_phase(ws, "lobby")
                connected.append((time.perf_counter() - begin) * 1000)
                await room_ready[code].wait()
                state = await receive_phase(ws, "writing")
                _, latency = await post(
                    i,
                    room + "/action",
                    {
                        "kind": "text",
                        "stage": state["stage"],
                        "game": state["game"],
                        "value": f"phrase-{i}",
                    },
                )
                wrote.append(latency)
                start = time.perf_counter()
                result = await receive_phase(ws, "generating")
                assert result["prompt"] != f"phrase-{i}"
                delivered.append((time.perf_counter() - start) * 1000)

        async def launch(code, room, players):
            await room_ready[code].wait()
            await post(players.start, room + "/action", {"kind": "start"})

        async with asyncio.TaskGroup() as group:
            for code, room, players in rooms:
                group.create_task(launch(code, room, players))
                for i in players:
                    group.create_task(player(i, code, room))

        def summary(values):
            values = sorted(values)
            return {
                "p50": round(statistics.median(values), 1),
                "p95": round(values[round((len(values) - 1) * 0.95)], 1),
            }

        return {
            "players": total,
            "received": len(delivered),
            "websocket_connect_ms": summary(connected),
            "write_ms": summary(wrote),
            "next_phase_wait_ms": summary(delivered),
        }


async def sampled(total: int, port: int, child: psutil.Process) -> dict:
    usage = []
    started = time.monotonic()

    def snapshot():
        cpu, memory = 0.0, 0
        for process in (child, *child.children(recursive=True)):
            try:
                times = process.cpu_times()
                cpu += times.user + times.system
                memory += process.memory_info().rss
            except psutil.NoSuchProcess:
                continue
        return cpu, memory

    async def sample():
        while True:
            usage.append(snapshot())
            await asyncio.sleep(0.10)

    watcher = asyncio.create_task(sample())
    try:
        result = await measure(total, port)
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    usage.append(snapshot())
    elapsed = time.monotonic() - started
    result["server_cpu_percent_avg"] = round(100 * max(cpu for cpu, _ in usage) / elapsed, 1)
    result["server_rss_peak_mib"] = round(max(rss for _, rss in usage) / 1024**2, 1)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--players", type=int, nargs="+", default=[5, 20, 50, 100])
    args = parser.parse_args()
    for total in args.players:
        if total < 2 or total > 100 or total == 51:
            parser.error("players must be 2–100 with at least two players in each room")
        port = 8766
        host = f"http://127.0.0.1:{port}"
        with subprocess.Popen(
            [sys.executable, "-m", "tests.serve"],
            env={**os.environ, "AI_PHONE_TEST_PORT": str(port), "AI_PHONE_TEST_ORIGIN": host},
            stderr=subprocess.DEVNULL,
        ) as server:
            try:
                print(
                    json.dumps(asyncio.run(sampled(total, port, psutil.Process(server.pid)))), flush=True
                )
            finally:
                process = psutil.Process(server.pid)
                for child in process.children(recursive=True):
                    child.terminate()
                server.terminate()


if __name__ == "__main__":
    main()
