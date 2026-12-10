# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

r"""Fire a burst of parallel gates API requests and report latency/queueing.

This reproduces the traffic pattern that has caused request queueing in
production: an automated client fetching the gates of hundreds of features at
once. Use it on staging to check that a scaling or caching change absorbs such
bursts before rolling it out to production.

Steps:
  1. List feature IDs from the target site's public features API.
  2. Send one GET /api/v0/features/{id}/gates request per feature, all at the
     same moment (or one batched request per 100 features with --batch).
  3. Report client-side latency percentiles and errors.
  4. Optionally (--check-logs), read the target project's App Engine request
     logs for the burst window (read-only) and report server-side queueing
     (protoPayload.pendingTime) and loading requests.

Exits non-zero if --max-p95 / --max-queued-5s thresholds are exceeded, so it
can gate a rollout.

Examples:
  python3 util/loadtest/gates_burst.py --num-features=5            # smoke test
  python3 util/loadtest/gates_burst.py --num-features=300 \\
      --check-logs --max-p95=2 --max-queued-5s=0
"""

import argparse
import concurrent.futures
import datetime
import json
import math
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

XSSI_PREFIX = ")]}'\n"
STAGING_URL = 'https://cr-status-staging.appspot.com'
STAGING_PROJECT = 'cr-status-staging'
PRODUCTION_HOSTS = ('chromestatus.com', 'cr-status.appspot.com')
BATCH_SIZE = 100  # GatesBatchAPI.MAX_FEATURE_IDS
USER_AGENT = 'chromestatus-gates-burst-test/1.0'


def fetch_json(url: str, timeout: float) -> dict:
    """GET a ChromeStatus JSON API URL, stripping the XSSI prefix."""
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8')
    if body.startswith(XSSI_PREFIX):
        body = body[len(XSSI_PREFIX) :]
    return json.loads(body)


def list_feature_ids(base_url: str, num: int, timeout: float) -> list[int]:
    """Return up to `num` feature IDs from the public features search API."""
    data = fetch_json(
        f'{base_url}/api/v0/features?num={num}&name_only=true', timeout
    )
    return [f['id'] for f in data.get('features', [])][:num]


def timed_get(url: str, timeout: float, start_gate: threading.Event) -> dict:
    """Wait for the shared start signal, then GET url and time it."""
    start_gate.wait()
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    t0 = time.perf_counter()
    status, error = None, None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception as e:  # noqa: BLE001  Report any network failure.
        error = type(e).__name__
    return {
        'url': url,
        'status': status,
        'error': error,
        'seconds': time.perf_counter() - t0,
    }


def percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile of an already-sorted list."""
    if not sorted_values:
        return math.nan
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def run_burst(urls: list[str], timeout: float) -> tuple[list[dict], float]:
    """Send all URLs at the same moment. Return results and wall time."""
    start_gate = threading.Event()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(urls)) as pool:
        futures = [pool.submit(timed_get, u, timeout, start_gate) for u in urls]
        time.sleep(0.5)  # Let every worker thread reach the start gate.
        t0 = time.perf_counter()
        start_gate.set()
        results = [f.result() for f in futures]
    return results, time.perf_counter() - t0


def summarize(results: list[dict], wall: float) -> dict:
    """Print and return client-side statistics for a burst."""
    ok = [r for r in results if r['status'] == 200]
    latencies = sorted(r['seconds'] for r in results)
    statuses: dict[str, int] = {}
    for r in results:
        key = str(r['status'] or r['error'])
        statuses[key] = statuses.get(key, 0) + 1
    stats = {
        'requests': len(results),
        'ok': len(ok),
        'statuses': statuses,
        'wall_seconds': wall,
        'p50': percentile(latencies, 50),
        'p95': percentile(latencies, 95),
        'p99': percentile(latencies, 99),
        'max': latencies[-1] if latencies else math.nan,
        'mean': statistics.fmean(latencies) if latencies else math.nan,
    }
    print(
        f'Client side: {stats["requests"]} requests in {wall:.1f}s wall time; '
        f'statuses {statuses}'
    )
    print(
        f'  latency p50={stats["p50"]:.2f}s p95={stats["p95"]:.2f}s '
        f'p99={stats["p99"]:.2f}s max={stats["max"]:.2f}s'
    )
    return stats


def check_logs(project: str, start: datetime.datetime, end: datetime.datetime):
    """Read request logs for the burst window (read-only) and summarize."""
    # Request logs can take a short while to be ingested.
    time.sleep(30)
    log_filter = (
        'resource.type="gae_app" '
        'log_id("appengine.googleapis.com/request_log") '
        f'protoPayload.userAgent:"{USER_AGENT}" '
        f'timestamp>="{start.isoformat()}" timestamp<="{end.isoformat()}"'
    )
    out = subprocess.run(
        [
            'gcloud',
            'logging',
            'read',
            log_filter,
            f'--project={project}',
            '--limit=5000',
            '--format=json(protoPayload.latency,protoPayload.pendingTime,'
            'protoPayload.wasLoadingRequest)',
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    entries = json.loads(out or '[]')

    def secs(value):
        return float(value.rstrip('s')) if value else 0.0

    pending = sorted(
        secs(e['protoPayload'].get('pendingTime')) for e in entries
    )
    loading = sum(
        1 for e in entries if e['protoPayload'].get('wasLoadingRequest')
    )
    queued_1s = sum(1 for p in pending if p >= 1)
    queued_5s = sum(1 for p in pending if p >= 5)
    print(
        f'Server side ({project} request logs): {len(entries)} entries; '
        f'queued>=1s={queued_1s} queued>=5s={queued_5s} '
        f'max pending={pending[-1] if pending else 0:.1f}s '
        f'loading requests={loading}'
    )
    return {
        'entries': len(entries),
        'queued_1s': queued_1s,
        'queued_5s': queued_5s,
        'loading': loading,
    }


def main() -> int:
    """Parse arguments, run the burst and evaluate thresholds."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--base-url', default=STAGING_URL)
    parser.add_argument(
        '--project',
        default=STAGING_PROJECT,
        help='GCP project whose request logs --check-logs reads.',
    )
    parser.add_argument('--num-features', type=int, default=300)
    parser.add_argument(
        '--batch',
        action='store_true',
        help='Use GET /api/v0/gates?feature_ids=... (100 IDs per request).',
    )
    parser.add_argument('--timeout', type=float, default=60)
    parser.add_argument(
        '--check-logs',
        action='store_true',
        help='Read request logs afterwards to report server-side queueing.',
    )
    parser.add_argument(
        '--max-p95', type=float, help='Fail if client p95 exceeds N seconds.'
    )
    parser.add_argument(
        '--max-queued-5s',
        type=int,
        help='Fail if more than N requests queued >= 5 s (needs --check-logs).',
    )
    parser.add_argument(
        '--allow-production',
        action='store_true',
        help='Required to target a production host. Do not use casually.',
    )
    args = parser.parse_args()

    base_url = args.base_url.rstrip('/')
    if any(host in base_url for host in PRODUCTION_HOSTS) and not (
        args.allow_production
    ):
        print('Refusing to target production without --allow-production.')
        return 2

    ids = list_feature_ids(base_url, args.num_features, args.timeout)
    if not ids:
        print('No feature IDs found.')
        return 2
    if args.batch:
        urls = [
            f'{base_url}/api/v0/gates?feature_ids='
            + ','.join(str(i) for i in ids[n : n + BATCH_SIZE])
            for n in range(0, len(ids), BATCH_SIZE)
        ]
    else:
        urls = [f'{base_url}/api/v0/features/{i}/gates' for i in ids]
    print(
        f'Bursting {len(urls)} {"batch " if args.batch else ""}gates requests '
        f'({len(ids)} features) at {base_url}'
    )

    start = datetime.datetime.now(datetime.timezone.utc)
    results, wall = run_burst(urls, args.timeout)
    end = datetime.datetime.now(datetime.timezone.utc)
    stats = summarize(results, wall)

    failed = False
    if args.max_p95 is not None and stats['p95'] > args.max_p95:
        print(f'FAIL: p95 {stats["p95"]:.2f}s > {args.max_p95}s')
        failed = True
    if stats['ok'] < stats['requests']:
        print(f'FAIL: {stats["requests"] - stats["ok"]} non-200 responses')
        failed = True
    if args.check_logs:
        server = check_logs(args.project, start, end)
        if (
            args.max_queued_5s is not None
            and server['queued_5s'] > args.max_queued_5s
        ):
            print(
                f'FAIL: {server["queued_5s"]} requests queued >= 5s '
                f'> {args.max_queued_5s}'
            )
            failed = True
    print('RESULT:', 'FAIL' if failed else 'PASS')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
