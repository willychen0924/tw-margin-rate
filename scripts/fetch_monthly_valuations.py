"""Append complete, matching official monthly releases to the private candidate only."""
import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urljoin

import requests
import xlrd

from monthly_valuations import MARKETS, for_history, read_months

TWSE = 'https://www.twse.com.tw/staticFiles/inspection/inspection/02/001/'
TPEX_LIST = 'https://www.tpex.org.tw/zh-tw/mainboard/trading/statistics/month/value.html'
TPEX = 'https://www.tpex.org.tw/www/zh-tw/statistics/monthlyRptMktDl?doc='
CPI = 'https://ws.dgbas.gov.tw/001/Upload/463/relfile/10315/2729/cpispl.xls'


def sheet(raw, name=None):
    book = xlrd.open_workbook(file_contents=raw, logfile=io.StringIO())
    return book.sheet_by_name(name) if name else book.sheet_by_index(0)


def number(value):
    if not isinstance(value, (int, float)) or not 0 < value < float('inf'):
        raise ValueError('官方月表數值無效')
    return Decimal(str(value))


def cpi_for(raw, day):
    s = sheet(raw, 'CPI')
    if '110年' not in str(s.row_values(1)) or s.cell_value(2, day.month) != f'{day.month}月':
        raise ValueError('CPI 基期或表頭有異動，需重新核對銜接方式')
    years = [i for i in range(3, s.nrows) if s.cell_value(i, 0) == day.year - 1911]
    if not years and day.month == 1 and day.year - 1912 in s.col_values(0):
        return None
    if len(years) != 1:
        raise ValueError('CPI 年份不符')
    value = s.cell_value(years[0], day.month)
    return None if value == '' else number(value)


def twse_pe(raw, day):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        item, = archive.infolist()
        if item.file_size > 10_000_000 or not item.filename.lower().endswith('.xls'):
            raise ValueError('證交所月報壓縮檔格式異常')
        s = sheet(archive.read(item))
    if '本益比' not in str(s.cell_value(8, 11)).replace(' ', ''):
        raise ValueError('證交所本益比欄位變動')
    rows = []
    year = None
    for i in range(9, s.nrows):
        label = re.sub(r'\s+', '', str(s.cell_value(i, 0)))
        match = re.fullmatch(r'(?:(\d+)年)?(\d{1,2})月', label)
        if not match:
            continue
        if match[1]:
            year = int(match[1]) + 1911
        rows.append((year, int(match[2]), i))
    if not rows or rows[-1][:2] != (day.year, day.month) or sum(r[:2] == rows[-1][:2] for r in rows) != 1:
        raise ValueError('證交所報表月份與目標不符')
    return number(s.cell_value(rows[-1][2], 11))


def tpex_pe(raw, day):
    s = sheet(raw)
    title = re.sub(r'\s+', '', str(s.cell_value(2, 5)))
    if (not re.fullmatch(rf'{day.year-1911}年0?{day.month}月\({day.year}/0?{day.month}\)', title)
            or '本益比' not in s.cell_value(8, 0) or '市值' not in s.cell_value(6, 0)):
        raise ValueError('櫃買中心月報年月或欄位不符')
    return number(s.cell_value(8, 5))


def tpex_url(day):
    # The report serial is assigned by TPEx. Look it up, never increment last month's ID.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(TPEX_LIST, wait_until='domcontentloaded', timeout=45000)
        years = page.locator('select:visible')
        years.first.wait_for()
        if years.count() != 4:
            raise ValueError('櫃買中心月報查詢欄位有變動')
        links = page.locator('table a[title*="市場概況月報 XLS"]')
        if years.first.input_value() != str(day.year):
            # In January the calendar defaults to the new year. Select the previous year.
            years.first.select_option(value=str(day.year))
            years.nth(1).select_option(value='1')
            years.nth(2).select_option(value=str(day.year))
            years.nth(3).select_option(value='12')
            page.get_by_role('button', name='查詢', exact=True).click()
        page.locator(f'table a[title*="下載 {day.year - 1911}/"][title*="市場概況月報 XLS"]').first.wait_for(timeout=20000)
        selected = links.and_(page.locator(f'a[title*="下載 {day.year - 1911}/{day.month:02d} "]'))
        if selected.count() == 0:
            return None
        href = selected.get_attribute('href') or ''
        url = urljoin(TPEX_LIST, href)
        if not re.fullmatch(re.escape(TPEX) + r'[0-9]+', url):
            raise ValueError('櫃買中心下載網址不符')
        return url


def download(url, path):
    with requests.Session() as session:
        if url.startswith(TPEX):
            from fetch_margin_money_history import TpexCertificateAdapter
            session.mount("https://www.tpex.org.tw", TpexCertificateAdapter())
        response = session.get(url, timeout=(10, 40), allow_redirects=False)
    if response.status_code == 404 and url.startswith(TWSE):
        return None
    if response.status_code != 200 or not response.content:
        raise RuntimeError(f'{path.name} 月報下載失敗，HTTP {response.status_code}')
    path.write_bytes(response.content)
    path.with_suffix(path.suffix + '.json').write_text(json.dumps({
        'url': url, 'sha256': hashlib.sha256(response.content).hexdigest()
    }), encoding='utf-8')
    return response.content


def stage_months(history, source, target):
    if source.resolve() == target.resolve() or target.exists():
        raise ValueError('月估值只可寫入新候選檔')
    shutil.copyfile(source, target)
    ends = {m: {r['date'][:7]: r for r in history['markets'][m]} for m in MARKETS}
    last = read_months(source)[-1]['date']
    current = history['metadata']['end'][:7]
    next_month = (date.fromisoformat(last).replace(day=28) + timedelta(days=4)).replace(day=1)
    cpi = None
    pending = None
    while next_month.isoformat()[:7] < current:
        key = next_month.isoformat()[:7]
        day = date.fromisoformat(ends['twse'][key]['date'])
        if ends['tpex'][key]['date'] != day.isoformat():
            raise ValueError(f'{key} 收盤日不一致')
        folder = target.parent / 'monthly-reports'
        folder.mkdir(exist_ok=True)
        if cpi is None:
            cpi = download(CPI, folder / 'cpispl.xls')
        index = cpi_for(cpi, day)
        if index is None:
            pending = f'{key} 等待 CPI'
            break
        name = day.strftime('%Y%m_C02001.zip')
        raw = download(TWSE + name, folder / name)
        if raw is None:
            pending = f'{key} 等待證交所月報'
            break
        pe = twse_pe(raw, day)
        link = tpex_url(day)
        if link is None:
            pending = f'{key} 等待櫃買中心月報'
            break
        otc = tpex_pe(download(link, folder / f'{key}-tpex.xls'), day)
        with target.open('a', encoding='utf-8', newline='') as f:
            csv.writer(f, lineterminator='\n').writerow(
                [day.isoformat(), index, ends['twse'][key]['index'], pe, ends['tpex'][key]['index'], otc])
        next_month = (next_month.replace(day=28) + timedelta(days=4)).replace(day=1)
    if not target.read_bytes().startswith(source.read_bytes()):
        raise RuntimeError('既有月估值遭改動')
    latest = for_history(history, target)[-1]
    status = {'last': latest, 'pending': pending}
    (target.parent / 'monthly-status.json').write_text(json.dumps(status, ensure_ascii=False), encoding='utf-8')
    print(f"月底估值截至 {latest['d']} {pending or ''}", flush=True)
    return status
