#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests

SEASON = 2026  # standings scrape target; bump when formula1.com publishes completed 2027 results
BASE = f'https://www.formula1.com/en/results/{SEASON}'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; F1StandingsBot/1.0)'}
REPO_DIR = Path(__file__).resolve().parents[1]
INDEX_PATH = REPO_DIR / 'index.html'

SLUG_RACE_NAME_MAP = {
    'australia': 'Australia',
    'china': 'China',
    'japan': 'Japan',
    'miami': 'Miami',
    'canada': 'Canada',
    'monaco': 'Monaco',
    'barcelona-catalunya': 'Barcelona-Catalunya',
    'bahrain': 'Bahrain',
    'austria': 'Austria',
    'great-britain': 'Great Britain',
    'belgium': 'Belgium',
    'hungary': 'Hungary',
    'netherlands': 'Netherlands',
    'italy': 'Italy',
    'spain': 'Spain',
    'azerbaijan': 'Azerbaijan',
    'singapore': 'Singapore',
    'united-states': 'United States',
    'mexico': 'Mexico',
    'brazil': 'Brazil',
    'las-vegas': 'Las Vegas',
    'qatar': 'Qatar',
    'abu-dhabi': 'Abu Dhabi',
}

TEAM_INFO = {
    'Mercedes': {'teamId': 'mercedes', 'color': '27F4D2'},
    'Ferrari': {'teamId': 'ferrari', 'color': 'E80020'},
    'McLaren': {'teamId': 'mclaren', 'color': 'FF8000'},
    'Red Bull Racing': {'teamId': 'redbullracing', 'color': '3671C6'},
    'Racing Bulls': {'teamId': 'racingbulls', 'color': '6692FF'},
    'Haas F1 Team': {'teamId': 'haasf1team', 'color': 'B6BABD'},
    'Williams': {'teamId': 'williams', 'color': '64C4FF'},
    'Audi': {'teamId': 'audi', 'color': 'FF0000'},
    'Alpine': {'teamId': 'alpine', 'color': '0093CC'},
    'Cadillac': {'teamId': 'cadillac', 'color': 'C4A35A'},
    'Aston Martin': {'teamId': 'astonmartin', 'color': '229971'},
}

NAT_MAP = {
    'Kimi Antonelli': 'ITA', 'Lewis Hamilton': 'GBR', 'George Russell': 'GBR', 'Charles Leclerc': 'MON',
    'Oscar Piastri': 'AUS', 'Lando Norris': 'GBR', 'Max Verstappen': 'NED', 'Isack Hadjar': 'FRA',
    'Pierre Gasly': 'FRA', 'Liam Lawson': 'NZL', 'Oliver Bearman': 'GBR', 'Franco Colapinto': 'ARG',
    'Arvid Lindblad': 'GBR', 'Carlos Sainz': 'ESP', 'Alexander Albon': 'THA', 'Esteban Ocon': 'FRA',
    'Gabriel Bortoleto': 'BRA', 'Fernando Alonso': 'ESP', 'Sergio Perez': 'MEX', 'Valtteri Bottas': 'FIN',
    'Lance Stroll': 'CAN', 'Nico Hulkenberg': 'GER',
}

FLAG_MAP = {
    'Australia': '🇦🇺', 'China': '🇨🇳', 'Japan': '🇯🇵', 'Austria': '🇦🇹', 'Great Britain': '🇬🇧',
    'Belgium': '🇧🇪', 'Hungary': '🇭🇺', 'Canada': '🇨🇦', 'Monaco': '🇲🇨', 'Miami': '🇺🇸',
    'Emilia-Romagna': '🇮🇹', 'Italy': '🇮🇹', 'Spain': '🇪🇸', 'Netherlands': '🇳🇱',
    'Singapore': '🇸🇬', 'Mexico': '🇲🇽', 'Brazil': '🇧🇷', 'Qatar': '🇶🇦', 'Abu Dhabi': '🇦🇪', 'Azerbaijan': '🇦🇿',
    'United States': '🇺🇸', 'Las Vegas': '🇺🇸', 'Bahrain': '🇧🇭', 'Barcelona-Catalunya': '🇪🇸'
}

RACE_NAME_MAP = {
    'Australia': '澳大利亚', 'China': '中国', 'Japan': '日本', 'Austria': '奥地利', 'Great Britain': '英国',
    'Belgium': '比利时', 'Hungary': '匈牙利', 'Canada': '加拿大', 'Monaco': '摩纳哥', 'Miami': '迈阿密',
    'Emilia-Romagna': '艾米利亚-罗马涅', 'Italy': '意大利', 'Spain': '西班牙', 'Netherlands': '荷兰',
    'Singapore': '新加坡', 'Mexico': '墨西哥', 'Brazil': '巴西', 'Qatar': '卡塔尔', 'Abu Dhabi': '阿布扎比', 'Azerbaijan': '阿塞拜疆',
    'United States': '美国', 'Las Vegas': '拉斯维加斯', 'Bahrain': '巴林', 'Barcelona-Catalunya': '巴塞罗那-加泰罗尼亚'
}


@dataclass(frozen=True)
class RaceTarget:
    round: int
    meeting: int
    slug: str
    race_name_en: str
    sprint: bool


@lru_cache(maxsize=None)
def fetch(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=45)
    r.raise_for_status()
    return r.text



def parse_race_date(raw: str, season: int = SEASON) -> datetime:
    """Parse formula1.com race-date cells in either day-month or month-day form.

    Accepts single days and ranges; ranges use the final day (race day).
    Examples: '08 Mar', 'Mar 08', '06 - 08 Mar', 'Mar 06 - 08', 'Mar 06 - Mar 08',
    optionally with a trailing year.
    """
    text = re.sub(r'\s+', ' ', str(raw).replace('\xa0', ' ').replace('Â', ' ').strip())
    if not text:
        raise ValueError('Empty race date')

    year_match = re.search(r'(20\d{2})$', text)
    year = int(year_match.group(1)) if year_match else season
    if year_match:
        text = text[: year_match.start()].strip(' ,')

    month = r'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec'
    patterns = [
        # 06 - 08 Mar / 06-08 Mar
        (rf'^(?P<d1>\d{{1,2}})\s*[-–—]\s*(?P<day>\d{{1,2}})\s+(?P<mon>{month})$', 'day_month'),
        # Mar 06 - 08 / Mar 06-08
        (rf'^(?P<mon>{month})\s+(?P<d1>\d{{1,2}})\s*[-–—]\s*(?P<day>\d{{1,2}})$', 'month_day'),
        # Mar 06 - Mar 08
        (rf'^(?P<mon1>{month})\s+(?P<d1>\d{{1,2}})\s*[-–—]\s*(?P<mon>{month})\s+(?P<day>\d{{1,2}})$', 'month_day'),
        # 08 Mar
        (rf'^(?P<day>\d{{1,2}})\s+(?P<mon>{month})$', 'day_month'),
        # Mar 08
        (rf'^(?P<mon>{month})\s+(?P<day>\d{{1,2}})$', 'month_day'),
    ]
    for pattern, _kind in patterns:
        m = re.fullmatch(pattern, text, flags=re.IGNORECASE)
        if not m:
            continue
        mon = m.group('mon')[:3].title()
        day = int(m.group('day'))
        return datetime.strptime(f'{day:02d} {mon} {year}', '%d %b %Y')
    raise ValueError(f'Unrecognized race date: {raw!r}')


def discover_completed_races() -> list[RaceTarget]:
    # The official season results table contains completed races, unlike the
    # page's navigation, which also includes future meetings and other sessions.
    # Meeting IDs identify events; they are not a chronological ordering.
    completed = []
    seen = set()
    link_re = re.compile(rf'/en/results/{SEASON}/races/(\d+)/([a-z-]+)/race-result')
    for row in extract_rows(fetch(f'{BASE}/races')):
        link = content_value(row[0])[3]['href']
        match = link_re.fullmatch(link)
        if not match or not flatten_text(content_value(row[-1])).strip():
            raise ValueError(f'Invalid race summary row: {link}')
        meeting, slug = int(match[1]), match[2]
        if meeting in seen:
            raise ValueError(f'Duplicate meeting {meeting}')
        seen.add(meeting)
        date = parse_race_date(flatten_text(content_value(row[1])).strip(), SEASON)
        completed.append((date, meeting, slug))
    completed.sort()
    if not completed or len({date for date, _, _ in completed}) != len(completed):
        raise ValueError('Empty or ambiguous official race dates')
    targets = []
    for number, (_, meeting, slug) in enumerate(completed, 1):
        race_base = f'{BASE}/races/{meeting}/{slug}'
        sprint = f'/en/results/{SEASON}/races/{meeting}/{slug}/sprint-results' in fetch(f'{race_base}/race-result')
        targets.append(RaceTarget(number, meeting, slug, SLUG_RACE_NAME_MAP.get(slug, slug.replace('-', ' ').title()), sprint))
    return targets


def extract_rows(text: str) -> list[list[dict[str, Any]]]:
    patterns = [
        r'rows\\":(\[\[.*?\]\]),\\"expandable\\":',
        r'rows":(\[\[.*?\]\]),"expandable":',
    ]
    raw = None
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            raw = m.group(1)
            break
    if raw is None:
        raise ValueError('rows block not found')
    raw = raw.encode('utf-8').decode('unicode_escape')
    return json.loads(raw)


def content_value(cell: Any) -> Any:
    if isinstance(cell, dict) and 'content' in cell:
        return cell['content']
    return cell


def flatten_text(node: Any) -> str:
    if node is None:
        return ''
    if isinstance(node, str):
        if node in ('$undefined',):
            return ''
        return node.replace('Â', ' ')
    if isinstance(node, (int, float)):
        return str(node)
    if isinstance(node, list):
        if node and node[0] == '$':
            if len(node) >= 4 and isinstance(node[3], dict):
                return flatten_text(node[3].get('children'))
            return ''
        parts = [flatten_text(x) for x in node]
        return ''.join(parts)
    if isinstance(node, dict):
        return flatten_text(node.get('children'))
    return ''


def parse_driver_standings() -> list[dict[str, Any]]:
    rows = extract_rows(fetch(f'{BASE}/drivers'))
    out = []
    for row in rows:
        pos = int(flatten_text(content_value(row[0])).strip())
        driver_node = content_value(row[1])
        href = ''
        if isinstance(driver_node, list) and len(driver_node) >= 4 and isinstance(driver_node[3], dict):
            href = driver_node[3].get('href', '')
        code = href.split('/drivers/')[-1].split('/')[0].lower()
        visible = flatten_text(driver_node).strip()
        if not re.fullmatch(r'[a-z0-9]{8}', code) or not re.search(r'[A-Z]{3}$', visible):
            raise ValueError(f'Invalid driver identity: {href} / {visible}')
        name = ' '.join(visible[:-3].split())
        nat = flatten_text(content_value(row[2])).strip()
        team = ' '.join(flatten_text(content_value(row[3])).split())
        points = int(flatten_text(content_value(row[4])).strip())
        team_meta = TEAM_INFO[team]
        out.append({
            'pos': pos,
            'name': name,
            'team': team,
            'teamId': team_meta['teamId'],
            'driverCode': code,
            'color': team_meta['color'],
            'points': points,
            'nat': nat or NAT_MAP.get(name, 'UNK'),
        })
    return out


def parse_team_standings() -> list[dict[str, Any]]:
    rows = extract_rows(fetch(f'{BASE}/team'))
    out = []
    for row in rows:
        pos = int(flatten_text(content_value(row[0])).strip())
        team = ' '.join(flatten_text(content_value(row[1])).split())
        points = int(flatten_text(content_value(row[2])).strip())
        out.append({'pos': pos, 'name': team, 'color': TEAM_INFO[team]['color'], 'points': points})
    return out


def parse_session_rows(target: RaceTarget, session: str, *, points: bool = False) -> dict[str, Any]:
    rows = extract_rows(fetch(f'{BASE}/races/{target.meeting}/{target.slug}/{session}'))
    parsed = {}
    for row in rows:
        node = content_value(row[2])
        match = re.search(rf'/common/f1/{SEASON}/[^/]+/([a-z0-9]{{8}})/', json.dumps(node))
        if not match or match[1] in parsed:
            raise ValueError(f'Unknown or duplicate driver at {target.slug} {session}')
        position = normalize_position(flatten_text(content_value(row[0])))
        if position is None:
            raise ValueError(f'Missing position at {target.slug} {session}')
        parsed[match[1]] = {
            'position': position,
            'points': int(flatten_text(content_value(row[-1])).strip()) if points else 0,
        }
    if not parsed:
        raise ValueError(f'Missing classification at {target.slug} {session}')
    return parsed


def build_race_results(targets: list[RaceTarget], standings: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    results = {driver['driverCode']: [] for driver in standings}
    for target in targets:
        race = parse_session_rows(target, 'race-result', points=True)
        qual = parse_session_rows(target, 'qualifying')
        sprint = parse_session_rows(target, 'sprint-results', points=True) if target.sprint else {}
        for code in sorted(race.keys() | qual.keys() | sprint.keys()):
            if code not in results:
                raise ValueError(f'{target.slug}: {code} is missing from season standings')
            gp = race.get(code, {})
            short = sprint.get(code, {})
            results[code].append({
                'round': target.round,
                'race': RACE_NAME_MAP.get(target.race_name_en, target.race_name_en),
                'flag': FLAG_MAP.get(target.race_name_en, '🏁'),
                'qual': qual.get(code, {}).get('position'),
                'sprint': short.get('position'),
                'result': gp.get('position'),
                'points': gp.get('points', 0) + short.get('points', 0),
            })

    for driver in standings:
        code = driver['driverCode']
        total = sum(row['points'] for row in results[code])
        if total != driver['points']:
            # The official pages may briefly be out of sync on race night.
            # Don't publish a mixed snapshot; the next refresh will retry.
            raise ValueError(f"{driver['name']}: history {total} vs standings {driver['points']}")
    return results


def normalize_position(value: str) -> Any:
    value = value.strip()
    if value.isdigit():
        return int(value)
    return value or None


def js_value(value: Any) -> str:
    if value is None:
        return 'null'
    if isinstance(value, str):
        escaped = value.replace('\\', '\\\\').replace("'", "\\'")
        return f"'{escaped}'"
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def format_js_object(obj: dict[str, Any], indent: int = 12) -> str:
    pad = ' ' * indent
    inner = ', '.join(f"{k}: {js_value(v)}" for k, v in obj.items())
    return pad + '{ ' + inner + ' }'


def format_driver_standings(data: list[dict[str, Any]]) -> str:
    lines = ['const DRIVER_STANDINGS = [']
    for item in data:
        lines.append(format_js_object(item) + ',')
    lines.append('        ];')
    return '\n'.join(lines)


def format_team_standings(data: list[dict[str, Any]]) -> str:
    lines = ['const TEAM_STANDINGS = [']
    for item in data:
        lines.append(format_js_object(item) + ',')
    lines.append('        ];')
    return '\n'.join(lines)


def format_race_results(data: dict[str, list[dict[str, Any]]]) -> str:
    lines = ['const RACE_RESULTS_2026 = {']
    items = list(data.items())
    for idx, (code, entries) in enumerate(items):
        lines.append(f"            '{code}': [")
        for entry in entries:
            lines.append(format_js_object(entry, indent=16) + ',')
        suffix = ',' if idx < len(items) - 1 else ''
        lines.append(f'            ]{suffix}')
    lines.append('        };')
    return '\n'.join(lines)


def replace_const_block(text: str, const_name: str, replacement: str) -> str:
    marker = f'const {const_name} = '
    start = text.find(marker)
    if start == -1:
        raise ValueError(f'{const_name} not found')
    brace_start = text.find('{' if const_name == 'RACE_RESULTS_2026' else '[', start)
    opener = text[brace_start]
    closer = '}' if opener == '{' else ']'
    depth = 0
    in_string = False
    quote = ''
    escape = False
    end = None
    for i in range(brace_start, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == quote:
                in_string = False
        else:
            if ch in ('\"', "'"):
                in_string = True
                quote = ch
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    semi = text.find(';', i)
                    end = semi + 1
                    break
    if end is None:
        raise ValueError(f'could not find end of {const_name}')
    return text[:start] + replacement + text[end:]


def update_comment(text: str, prefix: str, round_num: int, race_name_cn: str, date_str: str) -> str:
    pattern = re.compile(rf'// {re.escape(prefix)} \(.*?\) - \d{{4}}-\d{{2}}-\d{{2}} 更新')
    repl = f'// {prefix} ({race_name_cn}站后 R{round_num}) - {date_str} 更新'
    return pattern.sub(repl, text, count=1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--push', action='store_true')
    parser.add_argument('--no-commit', action='store_true')
    args = parser.parse_args()

    targets = discover_completed_races()
    target = targets[-1]
    print(f'Updating F1 through {target.race_name_en} GP (R{target.round}, meeting {target.meeting})')

    original = INDEX_PATH.read_text()
    driver_standings = parse_driver_standings()
    team_standings = parse_team_standings()
    race_results = build_race_results(targets, driver_standings)

    text = replace_const_block(original, 'RACE_RESULTS_2026', format_race_results(race_results))
    text = replace_const_block(text, 'DRIVER_STANDINGS', format_driver_standings(driver_standings))
    text = replace_const_block(text, 'TEAM_STANDINGS', format_team_standings(team_standings))
    if text != original:
        date_str = datetime.now().strftime('%Y-%m-%d')
        race_name_cn = RACE_NAME_MAP.get(target.race_name_en, target.race_name_en)
        for label in (f'{SEASON} 分站成绩', f'{SEASON} 积分榜', '车队积分榜'):
            text = update_comment(text, label, target.round, race_name_cn, date_str)

    if args.dry_run:
        tmp = INDEX_PATH.with_suffix('.index.tmp')
        tmp.write_text(text)
        print(f'dry-run wrote {tmp}')
        return 0

    INDEX_PATH.write_text(text)
    if args.no_commit:
        print('updated index.html without committing')
        return 0
    subprocess.run(['git', '-C', str(REPO_DIR), 'add', 'index.html'], check=True)
    msg = f'Update F1 standings after {target.race_name_en} GP (R{target.round})'
    commit = subprocess.run(['git', '-C', str(REPO_DIR), 'commit', '-m', msg], capture_output=True, text=True)
    if commit.returncode != 0:
        if 'nothing to commit' not in commit.stdout.lower() and 'nothing to commit' not in commit.stderr.lower():
            sys.stderr.write(commit.stdout + commit.stderr)
            return commit.returncode
    else:
        print(commit.stdout)
    if args.push:
        subprocess.run(['git', '-C', str(REPO_DIR), 'push'], check=True)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())

