#!/usr/bin/env python3
"""
Calendar testing script: copy and compare calendar tabs through the calendar service API.

Examples:
    # Copy a whole month, then a single day, on the development instance (port 7007)
    python scripts/calendar_test.py copy --from-tab "Prod September 2026" --to-tab "September 2026"
    python scripts/calendar_test.py copy --from-tab "Prod September 2026" --to-tab "September 2026" --day 10

    # Compare, printing only the differences (exit code 1 if there are any)
    python scripts/calendar_test.py compare --from-tab "Prod September 2026" --to-tab "September 2026"

    # Run against production (port 8007); copy requires --yes because it overwrites the target tab
    python scripts/calendar_test.py compare --environment prod --from-tab ... --to-tab ...

The service requires an X-API-Key header. The key is taken from --api-key, else from the environment
variable CALENDAR_API_KEY_DEVO / CALENDAR_API_KEY_PROD (matching --environment), else CALENDAR_API_KEY.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PORTS = {'devo': 7007, 'prod': 8007}


def call(method: str, base_url: str, path: str, params: dict, api_key: str) -> dict:
    """Call the service and return the decoded JSON body (exits with code 2 on connection errors)."""
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    request = urllib.request.Request(f"{base_url}{path}?{query}", method=method,
                                     headers={'X-API-Key': api_key} if api_key else {})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        # FastAPI reports bad parameters as a JSON body with a 4xx status
        try:
            return {'success': False, 'error': json.load(err)}
        except ValueError:
            return {'success': False, 'error': f"HTTP {err.code}"}
    except urllib.error.URLError as err:
        print(f"Could not reach {base_url}: {err.reason}", file=sys.stderr)
        sys.exit(2)


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy and compare calendar tabs through the calendar service.")
    parser.add_argument('command', choices=['copy', 'compare'])
    parser.add_argument('--from-tab', required=True, help='Source tab, e.g. "Prod September 2026"')
    parser.add_argument('--to-tab', required=True, help='Target tab, e.g. "September 2026"')
    parser.add_argument('--day', type=int, help='Day of month; the whole month if omitted')
    parser.add_argument('--environment', choices=['prod', 'devo'], default='devo',
                        help='Which instance to use: devo is port 7007, prod is port 8007 (default: devo)')
    parser.add_argument('--host', default='localhost')
    parser.add_argument('--api-key', help='X-API-Key value (default: CALENDAR_API_KEY_DEVO/_PROD or CALENDAR_API_KEY)')
    parser.add_argument('--yes', action='store_true', help='Confirm a copy that overwrites a tab on prod')
    args = parser.parse_args()

    base_url = f"http://{args.host}:{PORTS[args.environment]}"
    api_key = (args.api_key or os.environ.get(f"CALENDAR_API_KEY_{args.environment.upper()}")
               or os.environ.get('CALENDAR_API_KEY') or '')
    params = {'from_tab': args.from_tab, 'to_tab': args.to_tab, 'day': args.day}

    if args.command == 'copy':
        scope = f"day {args.day}" if args.day else "the whole month"
        print(f"[{args.environment}] Copying {scope}: '{args.from_tab}' -> '{args.to_tab}' (overwrites the target)", file=sys.stderr)
        if args.environment == 'prod':
            if not args.yes:
                print("Refusing to overwrite a production tab without --yes", file=sys.stderr)
                return 2
            params['confirm'] = 'true'
        result = call('POST', base_url, '/calendar/copy-month', params, api_key)
        print(json.dumps(result, indent=2))
        return 0 if result.get('success') else 1

    result = call('GET', base_url, '/calendar/compare-month', params, api_key)
    print(json.dumps(result, indent=2))
    if not result.get('success'):
        return 1
    return 0 if result.get('identical') else 1


if __name__ == '__main__':
    sys.exit(main())
