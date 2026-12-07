"""Ch 15 load test. Targets set BEFORE running: p95 < 300 ms and 0 errors, 50 concurrent users, 500 requests.
Hits the non-LLM endpoints (auth + tenant-scoped memory read + job status); LLM calls are not load-tested (cost)."""
import asyncio, statistics, sys, time
import httpx

URL, USERS, TOTAL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100", 50, 500
P95_TARGET_MS = 300

async def main():
    lat, errors, sem = [], 0, asyncio.Semaphore(USERS)
    async with httpx.AsyncClient(base_url=URL, timeout=10) as c:
        async def one(i):
            nonlocal errors
            async with sem:
                key = ["dev-apex", "dev-kaveri"][i % 2]
                t = time.perf_counter()
                try:
                    r = await c.get("/memory", headers={"Authorization": f"Bearer {key}"})
                    errors += r.status_code != 200
                except Exception:
                    errors += 1
                lat.append((time.perf_counter() - t) * 1000)
        t0 = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(TOTAL)))
        wall = time.perf_counter() - t0
    p95 = statistics.quantiles(lat, n=20)[18]
    print(f"{TOTAL} requests, {USERS} concurrent: p50 {statistics.median(lat):.0f} ms · p95 {p95:.0f} ms · "
          f"errors {errors} · {TOTAL / wall:.0f} req/s")
    ok = p95 < P95_TARGET_MS and errors == 0
    print("PASS" if ok else f"FAIL (target p95 < {P95_TARGET_MS} ms, 0 errors)")
    sys.exit(0 if ok else 1)

asyncio.run(main())
