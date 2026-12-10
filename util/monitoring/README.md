# ChromeStatus monitoring as code

Log-based metrics, alert policies and a dashboard for the ChromeStatus App
Engine app. They focus on **user-facing** behavior: the built-in App Engine
latency metric is dominated by warmup requests, cron and Cloud Tasks, so it
can't show regressions that users actually feel.

## What gets created

| Kind | Name | Purpose |
|---|---|---|
| Log metric | `user_facing_latency` | Latency distribution of user-facing requests to the `default` service (everything except `/tasks/`, `/cron/`, `/_ah/`, `/static/`) |
| Log metric | `user_facing_requests` | Count of those requests |
| Log metric | `user_facing_queued_5s` | Requests that waited 5 s or more for an instance (`pendingTime`), meaning traffic bursts outran warm capacity |
| Log metric | `user_facing_5xx` | User-facing 5xx responses |
| Alert | ChromeStatus: user-facing p95 latency high | Browser-like p95 above 2 s for 15 minutes |
| Alert | ChromeStatus: user-facing requests queueing | More than 50 browser-like requests queued 5 s or more in 10 minutes |
| Alert | ChromeStatus: user-facing 5xx errors | More than 10 user-facing 5xx in 5 minutes |
| Alert | ChromeStatus: Redis memory usage high | Memory above 80% for 15 minutes |
| Alert | ChromeStatus: Redis evicting keys | More than 100 evictions in 15 minutes |
| Dashboard | ChromeStatus health | Latency percentiles, queueing and traffic by client, 5xx, instances by state, billed instances, Redis |

All log metrics have an `automated_client` label, extracted from the user
agent (for example `Google-Apps-Script`, `Googlebot`, `curl`). It's empty for
browser-like traffic. Alerts on latency and queueing only consider
browser-like traffic, so known bots don't page anyone. The dashboard breaks
traffic and queueing down by client, so you can spot bursty bots.

Thresholds were chosen from two weeks of production request logs (late
November to early December 2026). Revisit them as traffic changes.

## Applying

Requires `gcloud auth login` with permission to manage logging metrics and
monitoring resources in the target project.

```bash
# Preview (read-only):
python3 util/monitoring/apply_monitoring.py --project=cr-status-staging --dry-run

# Apply. Notification channels must already exist; list them in the Cloud
# Console under Monitoring > Alerting > Edit notification channels.
python3 util/monitoring/apply_monitoring.py --project=cr-status \
    --notification-channel=<channel id>
```

The script is idempotent and only touches resources defined in this
directory. Alert policies it creates carry the
`managed_by: chromestatus-util-monitoring` label, and it won't modify
same-named policies that lack that label.

New log-based metrics only count log entries written after they are created,
so charts and alerts start empty.

## Burst testing

`util/loadtest/gates_burst.py` reproduces the burst traffic pattern on
staging. Use it to check that capacity or caching changes absorb bursts
before rolling them out to production.
