"""Lightweight stdlib concurrency benchmark for EduPilot AI (no extra packages).

Example:
    python backend/load_test.py --url http://127.0.0.1:8001 --users 50 --requests 200
"""

import argparse
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed


def hit(url, timeout):
    start = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "EduPilot-LoadTest/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as res:
            res.read()
            status = res.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception:
        status = 0
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return status, elapsed_ms


def percentile(values, pct):
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def main():
    parser = argparse.ArgumentParser(description="Benchmark EduPilot AI HTTP concurrency.")
    parser.add_argument("--url", default="http://127.0.0.1:8001/health/", help="Target URL")
    parser.add_argument("--users", type=int, default=50, help="Concurrent worker threads")
    parser.add_argument("--requests", type=int, default=200, help="Total requests to send")
    parser.add_argument("--timeout", type=float, default=10.0, help="Per-request timeout (s)")
    args = parser.parse_args()

    print(f"Testing {args.url} with {args.users} concurrent users, {args.requests} requests...")
    t0 = time.perf_counter()
    statuses = {}
    latencies = []
    with ThreadPoolExecutor(max_workers=max(1, args.users)) as pool:
        futures = [pool.submit(hit, args.url, args.timeout) for _ in range(args.requests)]
        for fut in as_completed(futures):
            code, ms = fut.result()
            statuses[code] = statuses.get(code, 0) + 1
            latencies.append(ms)
    total_s = max(time.perf_counter() - t0, 1e-6)
    ok = sum(v for k, v in statuses.items() if 200 <= k < 400)
    err = args.requests - ok
    print(f"Done in {total_s:.2f}s | RPS: {args.requests / total_s:.1f} | OK: {ok} | Errors: {err}")
    print(
        f"Latency ms -> min: {min(latencies):.1f} | p50: {statistics.median(latencies):.1f} | "
        f"p95: {percentile(latencies, 95):.1f} | p99: {percentile(latencies, 99):.1f} | max: {max(latencies):.1f}"
    )
    print(f"Status counts: {dict(sorted(statuses.items()))}")


if __name__ == "__main__":
    main()
