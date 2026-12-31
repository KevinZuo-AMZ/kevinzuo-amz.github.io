"""Import a verified Lingxing daily ASIN product export into local AMZ data.

Usage: python3 src/import_lingxing_product.py report.xlsx manifest.json
The manifest must specify exact stores, start_date and end_date. No API packages needed.
"""
import collections
import datetime as dt
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}


def rows_from_xlsx(path):
    with zipfile.ZipFile(path) as archive:
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            strings = [''.join(si.itertext()) for si in root.findall('m:si', NS)]
        root = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
        for row in root.findall('.//m:sheetData/m:row', NS):
            result = {}
            for cell in row:
                letter = re.match(r'[A-Z]+', cell.get('r', '')).group()
                value = cell.find('m:v', NS)
                inline = cell.find('m:is', NS)
                item = value.text if value is not None else ''.join(inline.itertext()) if inline is not None else ''
                result[letter] = strings[int(item)] if cell.get('t') == 's' and item else item
            yield result


def number(value):
    if value in ('', '-', None):
        return 0.0
    try:
        return float(str(value).replace(',', '').replace('$', '').replace('%', ''))
    except ValueError:
        return 0.0


ATTRIBUTE_COLUMNS = ('SKU', 'MSKU', '评分', '评论数', 'Buybox赢得率',
                     'FBA-可售', '可用库存', 'FBA库存可售天数',
                     '订单毛利率', '结算毛利率', '退款率', 'CVR',
                     '售价(总价)', '促销折扣', '大类排名', '小类排名')


def main(report, manifest, data_path):
    spec = json.loads(Path(manifest).read_text())
    actual_sha = hashlib.sha256(Path(report).read_bytes()).hexdigest()
    if actual_sha != spec.get('sha256'):
        raise ValueError('原始文件 SHA256 与 manifest 不符')
    if spec.get('report') != 'product_performance':
        raise ValueError('当前导入器仅接受产品表现报表')
    if spec.get('validation') != 'passed' or spec.get('page_total_check', {}).get('result') != 'matched':
        raise ValueError('页面合计与文件尚未完成对账')
    records = rows_from_xlsx(report)
    header = next(records)
    cols = {name: col for col, name in header.items()}
    required = ['日期', 'ASIN', '店铺', '国家', '销售额', '订单量', '销量', 'Sessions-Total',
                '广告花费', '广告销售额', '广告订单量']
    missing = [name for name in required if name not in cols]
    if missing:
        raise ValueError(f'缺少必需列: {missing}')
    def get(row, name):
        return row.get(cols.get(name, ''), '')
    daily = {}
    ads = []
    stores = collections.Counter()
    dates = set()
    ignored = 0
    latest_attributes = {}
    for row in records:
        day, store, asin = get(row, '日期'), get(row, '店铺'), get(row, 'ASIN')
        if not day:
            continue
        stores[store] += 1
        dates.add(day)
        if not (spec['start_date'] <= day <= spec['end_date']):
            raise ValueError(f'日期超出筛选范围: {day}')
        if store not in spec['stores'] or get(row, '国家') != '美国':
            raise ValueError(f'店铺或站点超出范围: {store}')
        if not asin or asin == '-':
            ignored += 1
            continue
        key = (day, store, asin.upper())
        if key not in daily:
            daily[key] = dict(date=day, store=store, pasin=get(row, '父ASIN').upper(), asin=asin.upper(),
                              name=get(row, '品名'), sales=0, orders=0, units=0, sessions=0,
                              naturalOrders=0, gross=0, refund=0, impr=0, clicks=0,
                              natClicks=0, adSpend=0, adSales=0, adUnits=0, adOrders=0,
                              cpc=0)
        item = daily[key]
        mapping = dict(sales='销售额', orders='订单量', units='销量', sessions='Sessions-Total',
                       naturalOrders='自然订单量', gross='订单毛利润', refund='退款金额',
                       impr='展示', clicks='点击', natClicks='自然点击量', adSpend='广告花费',
                       adSales='广告销售额', adUnits='广告销量', adOrders='广告订单量')
        for target, source in mapping.items():
            item[target] += number(get(row, source))
        if not item['name']:
            item['name'] = get(row, '品名')
        attribute_key = (store, asin.upper())
        previous = latest_attributes.get(attribute_key)
        if previous is None or day >= previous[0]:
            latest_attributes[attribute_key] = (day, {
                name: get(row, name) for name in ATTRIBUTE_COLUMNS if get(row, name) not in ('', None)
            })
        ads.append(dict(date=day, store=store, name=get(row, '品名') or get(row, '父ASIN'),
                        pasin=get(row, '父ASIN').upper(), asin=asin.upper(),
                        spend=number(get(row, '广告花费')), sales=number(get(row, '广告销售额')),
                        orders=number(get(row, '广告订单量')), impr=number(get(row, '展示')),
                        clicks=number(get(row, '点击')), cpc=0))
    if set(stores) != set(spec['stores']) or min(dates) != spec['start_date'] or max(dates) != spec['end_date']:
        raise ValueError(f'实际覆盖与任务卡不符: {dict(stores)} {min(dates)}~{max(dates)}')
    checked = spec['page_total_check']
    if (sum(stores.values()) != checked['source_rows'] or
            round(sum(x['sales'] for x in daily.values()), 2) != checked['source_sales'] or
            sum(x['units'] for x in daily.values()) != checked['source_units']):
        raise ValueError('文件行数、销量或销售额与页面合计不符')
    for item in daily.values():
        item['cpc'] = item['adSpend'] / item['clicks'] if item['clicks'] else 0
        latest_day, attributes = latest_attributes[(item['store'], item['asin'])]
        if item['date'] == latest_day:
            item['cols'] = attributes
            item['attributeDate'] = latest_day
    for item in ads:
        item['cpc'] = item['spend'] / item['clicks'] if item['clicks'] else 0
    data = json.loads(Path(data_path).read_text())
    start, end = spec['start_date'], spec['end_date']
    # Replace only the verified store/date scope. Other stores in the same period remain intact.
    covered = set(spec['stores'])
    keep = lambda x: not (start <= x['date'] <= end and x.get('store') in covered)
    data['perf']['detail'] = [x for x in data['perf']['detail'] if keep(x)] + list(daily.values())
    data['ad']['detail'] = [x for x in data['ad']['detail'] if keep(x)] + ads
    data['perf']['detail'].sort(key=lambda x: (x['date'], x.get('store', ''), x['asin']))
    data['ad']['detail'].sort(key=lambda x: (x['date'], x.get('store', ''), x['asin']))
    provenance = {'report': spec['report'], 'stores': spec['stores'],
                  'countries': spec.get('countries', []), 'currency': spec.get('currency', ''),
                  'timezone': spec.get('timezone', ''), 'dimension': spec.get('dimension', ''),
                  'start_date': start, 'end_date': end,
                  'file': Path(report).name, 'sha256': actual_sha,
                  'validation': spec['validation'], 'scope': spec.get('validated_scope', '')}
    data['perf']['source'] = provenance
    data['ad']['source'] = {**provenance,
                            'derived_from': 'product_performance',
                            'independent': False}
    data['_refreshedAt'] = dt.datetime.now(dt.timezone.utc).isoformat()
    Path(data_path).write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    print(json.dumps(dict(stores=stores, date_min=min(dates), date_max=max(dates),
                          source_rows=sum(stores.values()), excluded_store_summaries=ignored,
                          perf_rows=len(daily), ad_rows=len(ads)), ensure_ascii=False))


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit('Usage: import_lingxing_product.py report.xlsx manifest.json amz-data.json')
    main(*sys.argv[1:])
