"""The regions the build covers, by their Geofabrik names.

  python tools/states.py               -> all of them, as JSON (for the workflow)
  python tools/states.py "georgia, delaware"   -> just those, checked

Prints `states=<json list>` for $GITHUB_OUTPUT.
"""

import json
import sys

# https://download.geofabrik.de/north-america/us.html
STATES = [
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado',
    'connecticut', 'delaware', 'district-of-columbia', 'florida', 'georgia',
    'hawaii', 'idaho', 'illinois', 'indiana', 'iowa', 'kansas', 'kentucky',
    'louisiana', 'maine', 'maryland', 'massachusetts', 'michigan', 'minnesota',
    'mississippi', 'missouri', 'montana', 'nebraska', 'nevada', 'new-hampshire',
    'new-jersey', 'new-mexico', 'new-york', 'north-carolina', 'north-dakota',
    'ohio', 'oklahoma', 'oregon', 'pennsylvania', 'rhode-island',
    'south-carolina', 'south-dakota', 'tennessee', 'texas', 'utah', 'vermont',
    'virginia', 'washington', 'west-virginia', 'wisconsin', 'wyoming',
]


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ''
    wanted = [s.strip().lower().replace(' ', '-') for s in arg.split(',') if s.strip()]
    unknown = [s for s in wanted if s not in STATES]
    if unknown:
        sys.exit(f'unknown state(s): {", ".join(unknown)}')
    print('states=' + json.dumps(wanted or STATES))


if __name__ == '__main__':
    main()
