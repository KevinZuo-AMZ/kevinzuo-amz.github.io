"""Profile a Lingxing XLSX and reject files outside a verified export task.

Usage: python3 src/validate_lingxing_export.py report.xlsx [manifest.json]
Without a manifest this only profiles the file; it never declares it verified.
"""
import datetime as dt
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
HEADER_WORDS = ('日期', '时间', '店铺', '国家', 'ASIN', 'SKU', '销售额', '订单量',
                '销量', '毛利润', '广告花费', '库存', '可售')


def number(value):
    try:
        return float(str(value).replace(',', '').replace('$', '').strip())
    except (ValueError, TypeError):
        return 0.0


def parse_day(value):
    s = str(value or '').strip()
    match = re.search(r'(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})', s)
    if match:
        try:
            return dt.date(*map(int, match.groups())).isoformat()
        except ValueError:
            return ''
    if re.fullmatch(r'\d{8}', s) and s.startswith('20'):
        try:
            return dt.datetime.strptime(s, '%Y%m%d').date().isoformat()
        except ValueError:
            return ''
    try:
        serial = float(s)
        if 40000 <= serial <= 90000:
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(serial))).isoformat()
    except ValueError:
        pass
    return ''


def sheet_rows(archive, sheet_path, strings):
    root = ET.fromstring(archive.read(sheet_path))
    for row in root.findall('.//m:sheetData/m:row', NS):
        cells = {}
        for cell in row.findall('m:c', NS):
            match = re.match(r'[A-Z]+', cell.get('r', ''))
            if not match:
                continue
            index = 0
            for char in match.group():
                index = index * 26 + ord(char) - 64
            raw = cell.find('m:v', NS)
            inline = cell.find('m:is', NS)
            value = raw.text if raw is not None else ''.join(inline.itertext()) if inline is not None else ''
            if cell.get('t') == 's' and value:
                value = strings[int(value)]
            cells[index - 1] = value or ''
        yield [cells.get(i, '') for i in range(max(cells, default=-1) + 1)]


def profile(path):
    result = {'file': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'sheets': []}
    with zipfile.ZipFile(path) as archive:
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            strings = [''.join(item.itertext()) for item in root.findall('m:si', NS)]
        sheets = sorted((name for name in archive.namelist()
                         if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', name)),
                        key=lambda name: int(re.search(r'sheet(\d+)', name).group(1)))
        for sheet in sheets:
            rows = list(sheet_rows(archive, sheet, strings))
            candidates = [(sum(any(word.lower() in str(cell).lower() for word in HEADER_WORDS)
                               for cell in row), i) for i, row in enumerate(rows[:30])]
            score, header_index = max(candidates, default=(0, 0))
            item = {'sheet': sheet, 'header_row': header_index + 1 if score >= 2 else None,
                    'columns': [], 'rows': 0, 'detail_rows': 0, 'stores': [],
                    'countries': [], 'date_min': '', 'date_max': '',
                    'invalid_date_rows': 0, 'missing_store_rows': 0, 'sales_sum': 0.0,
                    'units_sum': 0.0}
            if score < 2:
                result['sheets'].append(item)
                continue
            header = [str(v).strip() for v in rows[header_index]]
            item['columns'] = header
            lookup = {name: index for index, name in enumerate(header) if name}
            get = lambda row, key: row[lookup[key]] if key in lookup and lookup[key] < len(row) else ''
            date_key = next((key for key in lookup if '日期' in key or '时间' in key), None)
            store_key = next((key for key in lookup if '店铺' in key), None)
            country_key = next((key for key in lookup if key == '国家'), None)
            stores, countries, dates = set(), set(), []
            for row in rows[header_index + 1:]:
                if not any(str(v).strip() for v in row):
                    continue
                item['rows'] += 1
                if store_key and get(row, store_key): stores.add(str(get(row, store_key)).strip())
                elif store_key: item['missing_store_rows'] += 1
                if country_key and get(row, country_key): countries.add(str(get(row, country_key)).strip())
                day = parse_day(get(row, date_key)) if date_key else ''
                if day: dates.append(day)
                elif date_key: item['invalid_date_rows'] += 1
                if 'ASIN' in lookup and str(get(row, 'ASIN')).strip() in ('', '-'):
                    continue
                item['detail_rows'] += 1
                item['sales_sum'] += number(get(row, '销售额'))
                item['units_sum'] += number(get(row, '销量'))
            item.update(stores=sorted(stores), countries=sorted(countries),
                        date_min=min(dates, default=''), date_max=max(dates, default=''),
                        sales_sum=round(item['sales_sum'], 2), units_sum=round(item['units_sum'], 2))
            result['sheets'].append(item)
    return result


def verify(result, manifest):
    errors = []
    if result['sha256'] != manifest.get('sha256'): errors.append('SHA256 不匹配')
    sheets = [sheet for sheet in result['sheets'] if sheet['header_row']]
    if not sheets:
        return ['未识别到可验证的表头']
    sheet = max(sheets, key=lambda x: x['rows'])
    start, end = manifest.get('start_date'), manifest.get('end_date')
    if not start or not end or start > end:
        errors.append('manifest 缺少有效的目标日期')
    elif not sheet['date_min'] or not sheet['date_max'] or sheet['date_min'] < start or sheet['date_max'] > end:
        errors.append('文件实际日期与目标范围不一致')
    elif (sheet['date_min'] != start or sheet['date_max'] != end) and manifest.get('page_filter_check') != 'matched':
        errors.append('文件没有覆盖目标起止日，且缺少页面日期筛选核验')
    if sheet['invalid_date_rows']:
        errors.append('有无法解析或缺失日期的数据行')
    if sheet['missing_store_rows']:
        errors.append('有缺失店铺的数据行')
    if set(sheet['stores']) != set(manifest.get('stores', [])):
        errors.append('文件店铺集合与目标不一致')
    if manifest.get('actual_date_start') and sheet['date_min'] != manifest['actual_date_start']:
        errors.append('文件首日与 manifest 记录不一致')
    if manifest.get('actual_date_end') and sheet['date_max'] != manifest['actual_date_end']:
        errors.append('文件末日与 manifest 记录不一致')
    if manifest.get('countries') and set(sheet['countries']) != set(manifest['countries']):
        errors.append('文件国家集合与目标不一致')
    if manifest.get('required_columns') and not set(manifest['required_columns']).issubset(sheet['columns']):
        errors.append('缺少任务要求的字段')
    if manifest.get('row_count') is not None and sheet['rows'] != manifest['row_count']:
        errors.append('文件行数与目标不一致')
    totals = manifest.get('page_total_check', {})
    for key, actual in [('source_rows', sheet['rows']), ('source_sales', sheet['sales_sum']),
                        ('source_units', sheet['units_sum'])]:
        if key in totals and abs(number(totals[key]) - actual) > (0.01 if key == 'source_sales' else 0):
            errors.append(key + ' 与页面合计不一致')
    return errors


def main(argv):
    if argv in (['-h'], ['--help']):
        print('Usage: validate_lingxing_export.py report.xlsx [manifest.json]')
        return 0
    if len(argv) not in (1, 2):
        raise SystemExit('Usage: validate_lingxing_export.py report.xlsx [manifest.json]')
    path = Path(argv[0])
    result = profile(path)
    if len(argv) == 2:
        result['errors'] = verify(result, json.loads(Path(argv[1]).read_text()))
        result['validation'] = 'passed' if not result['errors'] else 'blocked'
    else:
        result['validation'] = 'profile_only'
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['validation'] != 'blocked' else 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
