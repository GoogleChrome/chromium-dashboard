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

r"""Create or update ChromeStatus log-based metrics, alerts and dashboards.

The definitions live next to this script as JSON files:
  log_metrics/*.json      Cloud Logging log-based metrics.
  alert_policies/*.json   Cloud Monitoring alert policies.
  dashboards/*.json       Cloud Monitoring dashboards.

The script is idempotent: resources are matched by metric name or display
name, created if missing, updated if they differ, and left alone otherwise.
Resources that are not defined here are never modified or deleted.

Only the Python standard library and an authenticated `gcloud` are needed.

Usage:
  # Show what would change (read-only):
  python3 util/monitoring/apply_monitoring.py --project=cr-status-staging \\
      --dry-run
  # Apply, sending alert notifications to existing notification channels:
  python3 util/monitoring/apply_monitoring.py --project=cr-status \\
      --notification-channel=<channel-id>
"""

import argparse
import copy
import glob
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
LOGGING_API = 'https://logging.googleapis.com/v2'
MONITORING_API = 'https://monitoring.googleapis.com'
MANAGED_LABEL = {'managed_by': 'chromestatus-util-monitoring'}

# Fields set by the server that must be ignored when comparing resources.
SERVER_FIELDS = {
    'name',
    'creationRecord',
    'mutationRecord',
    'createTime',
    'updateTime',
    'etag',
    'version',
    'metricDescriptor',  # Server adds type/labels; compared separately.
}


class ApiError(Exception):
    """An HTTP error returned by a Google Cloud API."""


class Client:
    """Minimal authenticated JSON client for Google Cloud REST APIs."""

    def __init__(self, dry_run: bool):
        """Fetch an access token from gcloud for subsequent requests."""
        self.dry_run = dry_run
        self.token = subprocess.check_output(
            ['gcloud', 'auth', 'print-access-token'], text=True
        ).strip()

    def request(
        self, method: str, url: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request and return the decoded JSON response."""
        if method != 'GET' and self.dry_run:
            raise AssertionError('Mutating request attempted in dry-run mode')
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                'Authorization': f'Bearer {self.token}',
                'Content-Type': 'application/json',
            },
        )
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise ApiError(
                f'{method} {url} -> {e.code}: {e.read().decode()[:500]}'
            ) from e
        return json.loads(raw) if raw else {}

    def list_all(self, url: str, field: str) -> list[dict[str, Any]]:
        """Return every item of a paginated list response."""
        items: list[dict[str, Any]] = []
        page_token = ''
        while True:
            sep = '&' if '?' in url else '?'
            page_url = f'{url}{sep}pageSize=100'
            if page_token:
                page_url += '&pageToken=' + urllib.parse.quote(page_token)
            resp = self.request('GET', page_url)
            items.extend(resp.get(field, []))
            page_token = resp.get('nextPageToken', '')
            if not page_token:
                return items


def load_definitions(subdir: str) -> list[dict[str, Any]]:
    """Load all JSON definitions from a subdirectory, sorted by file name."""
    defs = []
    for path in sorted(glob.glob(os.path.join(HERE, subdir, '*.json'))):
        with open(path, encoding='utf-8') as f:
            defs.append(json.load(f))
    return defs


def strip_server_fields(resource: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a resource without server-populated fields."""
    return {k: v for k, v in resource.items() if k not in SERVER_FIELDS}


def differs(desired: dict[str, Any], existing: dict[str, Any]) -> bool:
    """True if any field we define differs from the existing resource."""
    for key, value in strip_server_fields(desired).items():
        if existing.get(key) != value:
            return True
    return False


def apply_log_metrics(client: Client, project: str) -> list[str]:
    """Create or update log-based metrics. Return a list of actions."""
    actions = []
    base = f'{LOGGING_API}/projects/{project}/metrics'
    existing = {m['name']: m for m in client.list_all(base, 'metrics')}
    for metric in load_definitions('log_metrics'):
        name = metric['name']
        current = existing.get(name)
        if current is None:
            actions.append(f'CREATE log metric {name}')
            if not client.dry_run:
                client.request('POST', base, metric)
        elif differs(metric, current) or (
            metric['metricDescriptor'].get('valueType')
            != current.get('metricDescriptor', {}).get('valueType')
        ):
            actions.append(f'UPDATE log metric {name}')
            if not client.dry_run:
                client.request(
                    'PUT', f'{base}/{urllib.parse.quote(name)}', metric
                )
        else:
            actions.append(f'unchanged log metric {name}')
    return actions


def apply_alert_policies(
    client: Client, project: str, channels: list[str]
) -> list[str]:
    """Create or update alert policies. Return a list of actions."""
    actions = []
    base = f'{MONITORING_API}/v3/projects/{project}/alertPolicies'
    existing = {
        p['displayName']: p for p in client.list_all(base, 'alertPolicies')
    }
    channel_names = [
        c
        if c.startswith('projects/')
        else f'projects/{project}/notificationChannels/{c}'
        for c in channels
    ]
    for policy in load_definitions('alert_policies'):
        desired = copy.deepcopy(policy)
        desired['userLabels'] = {
            **desired.get('userLabels', {}),
            **MANAGED_LABEL,
        }
        desired['notificationChannels'] = channel_names
        title = desired['displayName']
        current = existing.get(title)
        if current is None:
            actions.append(f'CREATE alert policy "{title}"')
            if not client.dry_run:
                client.request('POST', base, desired)
        elif (
            current.get('userLabels', {}).get('managed_by')
            != (MANAGED_LABEL['managed_by'])
        ):
            actions.append(
                f'SKIP alert policy "{title}": exists but is not managed by '
                'this script'
            )
        elif differs_policy(desired, current):
            actions.append(f'UPDATE alert policy "{title}"')
            if not client.dry_run:
                desired['name'] = current['name']
                client.request(
                    'PATCH', f'{MONITORING_API}/v3/{current["name"]}', desired
                )
        else:
            actions.append(f'unchanged alert policy "{title}"')
    return actions


def differs_policy(desired: dict[str, Any], current: dict[str, Any]) -> bool:
    """Compare alert policies, ignoring server-assigned condition names."""
    current = copy.deepcopy(current)
    for condition in current.get('conditions', []):
        condition.pop('name', None)
    return differs(desired, current)


def apply_dashboards(client: Client, project: str) -> list[str]:
    """Create or update dashboards. Return a list of actions."""
    actions = []
    base = f'{MONITORING_API}/v1/projects/{project}/dashboards'
    existing = {
        d['displayName']: d for d in client.list_all(base, 'dashboards')
    }
    for dashboard in load_definitions('dashboards'):
        desired = copy.deepcopy(dashboard)
        desired['labels'] = {**desired.get('labels', {}), 'chromestatus': ''}
        title = desired['displayName']
        current = existing.get(title)
        if current is None:
            actions.append(f'CREATE dashboard "{title}"')
            if not client.dry_run:
                client.request('POST', base, desired)
        elif differs(desired, current):
            actions.append(f'UPDATE dashboard "{title}"')
            if not client.dry_run:
                desired['etag'] = current['etag']
                desired['name'] = current['name']
                client.request(
                    'PATCH', f'{MONITORING_API}/v1/{current["name"]}', desired
                )
        else:
            actions.append(f'unchanged dashboard "{title}"')
    return actions


def main() -> int:
    """Parse arguments and apply all definitions."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument(
        '--project', required=True, help='e.g. cr-status or cr-status-staging'
    )
    parser.add_argument(
        '--notification-channel',
        action='append',
        default=[],
        help='Notification channel ID or full name for alert policies. '
        'Repeat for several channels. Alerts without channels still show '
        'as incidents in the Cloud Console.',
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Only read the current configuration and print planned actions.',
    )
    args = parser.parse_args()

    client = Client(dry_run=args.dry_run)
    mode = 'DRY RUN (no changes)' if args.dry_run else 'APPLY'
    print(f'{mode}: project {args.project}')
    # Log metrics must exist before alert policies or dashboards that use
    # them can be created.
    steps = [
        lambda: apply_log_metrics(client, args.project),
        lambda: apply_alert_policies(
            client, args.project, args.notification_channel
        ),
        lambda: apply_dashboards(client, args.project),
    ]
    try:
        for step in steps:
            for action in step():
                print(f'  {action}')
    except ApiError as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
