from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from io import BytesIO
import json
import os
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zipfile

import yfinance as yf

KST = timezone(timedelta(hours=9))
with open("holdings.json", encoding="utf-8") as holdings_file:
  HOLDINGS = json.load(holdings_file)["holdings"]

MARKETS = [
    {"name": "S&P 500", "symbol": "^GSPC", "region": "미국"},
    {"name": "NASDAQ 종합", "symbol": "^IXIC", "region": "미국"},
    {
        "name": "미국 10년물 국채금리",
        "symbol": "^TNX",
        "region": "미국",
        "currency": "PERCENT",
    },
    {"name": "필라델피아 반도체지수", "symbol": "^SOX", "region": "미국"},
    {"name": "다우존스", "symbol": "^DJI", "region": "미국"},
    {"name": "코스피", "symbol": "^KS11", "region": "한국"},
    {"name": "코스닥", "symbol": "^KQ11", "region": "한국"},
    {"name": "니케이 225", "symbol": "^N225", "region": "일본"},
    {"name": "항셍", "symbol": "^HSI", "region": "홍콩"},
    {"name": "유로스톡스 50", "symbol": "^STOXX50E", "region": "유럽"},
]
DART_ETF_CODES = {"453850", "364980", "0131V0", "493810", "0177N0"}

DIRECT_RSS_FEEDS = [
    {
        "name": "한국경제 증권",
        "url": "https://www.hankyung.com/feed/finance",
        "category": "세계증시·경제",
        "region": "한국",
    },
    {
        "name": "한국경제 국제",
        "url": "https://www.hankyung.com/feed/international",
        "category": "세계증시·경제",
        "region": "글로벌",
    },
    {
        "name": "매일경제 증권",
        "url": "https://www.mk.co.kr/rss/50200011/",
        "category": "세계증시·경제",
        "region": "한국",
    },
    {
        "name": "매일경제 경제",
        "url": "https://www.mk.co.kr/rss/30100041/",
        "category": "세계증시·경제",
        "region": "한국",
    },
    {
        "name": "연합인포맥스",
        "url": "https://news.einfomax.co.kr/rss/allArticle.xml",
        "category": "세계증시·경제",
        "region": "한국",
    },
    {
        "name": "CNBC Top News",
        "url": (
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"
        ),
        "category": "세계증시·경제",
        "region": "미국",
    },
    {
        "name": "CNBC Finance",
        "url": (
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"
        ),
        "category": "세계증시·경제",
        "region": "미국",
    },
    {
        "name": "MarketWatch",
        "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        "category": "세계증시·경제",
        "region": "미국",
    },
]

TICKER_KEYWORDS = {
    "005490": ["posco", "포스코"],
    "000660": ["sk hynix", "sk하이닉스", "하이닉스"],
    "IONQ": ["ionq", "아이온큐", "양자컴퓨터"],
    "364980": ["2차전지", "리튬", "배터리", "lithium", "battery"],
    "009900": ["명신산업"],
    "067370": ["선바이오"],
    "336260": ["두산퓨얼셀", "수소연료전지"],
    "0131V0": ["우주항공", "aerospace", "space"],
    "493810": ["ai", "빅테크", "엔비디아", "nvidia"],
}


def now_kst():
  return datetime.now(KST)


def fetch_json(url, params=None):
  if params:
    url = url + "?" + urlencode(params)
  request = Request(url, headers={"User-Agent": "WFI-Portfolio-Briefing/1.0"})
  with urlopen(request, timeout=30) as response:
    return json.loads(response.read().decode("utf-8"))


def clean_html(value):
  value = re.sub(r"<[^>]+>", " ", value or "")
  return " ".join(unescape(value).split())


def decode_bytes(raw_bytes):
  for enc in ("utf-8", "euc-kr", "cp949"):
    try:
      return raw_bytes.decode(enc)
    except UnicodeDecodeError:
      continue
  return raw_bytes.decode("utf-8", errors="replace")


def parse_signed_int(val):
  if isinstance(val, bool) or val is None:
    return None
  if isinstance(val, (int, float)):
    return int(round(val))
  text = str(val).strip().replace("−", "-")
  if not text:
    return None
  cleaned = re.sub(r"[^0-9+\-]", "", text)
  if not cleaned or cleaned in ("+", "-"):
    return None
  try:
    return int(cleaned)
  except ValueError:
    return None


def normalize_date_str(val):
  if not val:
    return None
  s = str(val).strip()
  m = re.search(r"\b(\d{4})[.\-/](\d{2})[.\-/](\d{2})\b", s)
  if m:
    return f"{m.group(1)}.{m.group(2)}.{m.group(3)}"
  m8 = re.search(r"\b(20\d{2})(\d{2})(\d{2})\b", s)
  if m8:
    return f"{m8.group(1)}.{m8.group(2)}.{m8.group(3)}"
  return None


def extract_flow_from_html_table(html_text):
  rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html_text, flags=re.S | re.I)
  parsed_days = []
  for row in rows:
    cols = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S | re.I)
    if len(cols) < 3:
      continue
    date_str = normalize_date_str(clean_html(cols[0]))
    if not date_str:
      continue
    numeric_vals = [
        v
        for v in (parse_signed_int(clean_html(col)) for col in cols[1:])
        if v is not None
    ]
    inst_net = numeric_vals[-2] if len(numeric_vals) >= 2 else None
    foreign_net = numeric_vals[-1] if len(numeric_vals) >= 1 else None
    if inst_net is not None or foreign_net is not None:
      parsed_days.append({
          "date": date_str,
          "institution_net": inst_net if inst_net is not None else 0,
          "foreign_net": foreign_net if foreign_net is not None else 0,
      })
    if len(parsed_days) >= 5:
      break
  return parsed_days


def _extract_flow_from_dict(obj):
  if not isinstance(obj, dict):
    return None

  date_keys = (
      "localTrdd",
      "trdDate",
      "date",
      "bizDate",
      "dt",
      "baseDate",
      "stck_bsop_date",
  )
  foreign_keys = (
      "frgnPureBuyQuant",
      "frgnNetBuyQty",
      "foreignNetBuy",
      "foreignNet",
      "frgnNet",
      "frgnBuyQuant",
      "frgn_ntby_qty",
      "foreign",
  )
  inst_keys = (
      "orgPureBuyQuant",
      "instNetBuyQty",
      "institutionNetBuy",
      "institutionNet",
      "instNet",
      "orgnNet",
      "orgBuyQuant",
      "prsn_ntby_qty",
      "institution",
      "organ",
  )

  date_str = None
  for dk in date_keys:
    if dk in obj and obj[dk]:
      date_str = normalize_date_str(obj[dk])
      if date_str:
        break
  if not date_str:
    for k, v in obj.items():
      if any(w in k.lower() for w in ("date", "trd", "dt")):
        date_str = normalize_date_str(v)
        if date_str:
          break
  if not date_str:
    return None

  f_val = None
  for fk in foreign_keys:
    if fk in obj:
      f_val = parse_signed_int(obj[fk])
      if f_val is not None:
        break

  i_val = None
  for ik in inst_keys:
    if ik in obj:
      i_val = parse_signed_int(obj[ik])
      if i_val is not None:
        break

  if f_val is None and i_val is None:
    return None

  return {
      "date": date_str,
      "institution_net": i_val if i_val is not None else 0,
      "foreign_net": f_val if f_val is not None else 0,
  }


def _walk_json_for_days(node, day_map):
  if isinstance(node, dict):
    entry = _extract_flow_from_dict(node)
    if entry and entry["date"] not in day_map:
      day_map[entry["date"]] = entry
    for v in node.values():
      _walk_json_for_days(v, day_map)
  elif isinstance(node, list):
    for item in node:
      _walk_json_for_days(item, day_map)


def fetch_naver_investor_flow(ticker):
  """국내 개별 종목 외국인·기관 순매매 동향(최근 5거래일) 수집"""
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
          "Mobile/15E148 Safari/604.1"
      ),
      "Referer": f"https://m.stock.naver.com/domestic/stock/{ticker}/total",
      "Accept": "application/json, text/html, */*",
      "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
  }

  api_endpoints = [
      f"https://m.stock.naver.com/api/stock/{ticker}/investor?page=1&pageSize=10",
      f"https://api.stock.naver.com/stock/{ticker}/investor?page=1&pageSize=10",
  ]

  day_map = {}
  diag_notes = []

  for api_url in api_endpoints:
    try:
      req = Request(api_url, headers=headers)
      with urlopen(req, timeout=15) as resp:
        raw = resp.read()
      text = decode_bytes(raw).strip()
      if text.startswith("{") or text.startswith("["):
        data = json.loads(text)
        _walk_json_for_days(data, day_map)
        keys_info = (
            list(data.keys())[:8]
            if isinstance(data, dict)
            else f"list[{len(data)}]"
        )
        diag_notes.append(f"{api_url.split('?')[0]} -> json keys={keys_info}")
        if day_map:
          break
      else:
        diag_notes.append(f"{api_url.split('?')[0]} -> non-json len={len(text)}")
    except Exception as exc:
      diag_notes.append(f"{api_url.split('?')[0]} -> err={exc}")

  if not day_map:
    page_urls = [
        f"https://m.stock.naver.com/domestic/stock/{ticker}/investor",
        f"https://finance.naver.com/item/frgn.naver?code={ticker}",
    ]
    for p_url in page_urls:
      try:
        req = Request(p_url, headers=headers)
        with urlopen(req, timeout=20) as resp:
          html_text = decode_bytes(resp.read())

        table_days = extract_flow_from_html_table(html_text)
        if table_days:
          for d in table_days:
            day_map[d["date"]] = d
          break

        next_blocks = re.findall(
            r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
            html_text,
            flags=re.S | re.I,
        )
        for block in next_blocks:
          try:
            _walk_json_for_days(json.loads(block), day_map)
          except Exception:
            pass

        script_chunks = re.findall(
            r"<script[^>]*>(.*?)</script>", html_text, flags=re.S | re.I
        )
        has_investor_kw = any(
            re.search(r"investor|frgn|foreign|순매수", ch, flags=re.I)
            for ch in script_chunks
        )
        diag_notes.append(
            f"{p_url} -> len={len(html_text)}, scripts={len(script_chunks)}, "
            f"inv_kw={has_investor_kw}"
        )
        if day_map:
          break
      except Exception as exc:
        diag_notes.append(f"{p_url} -> err={exc}")

  if not day_map:
    print(f"수급 파싱 결과 없음 ({ticker}): {' | '.join(diag_notes[:4])}")
    return None

  sorted_days = sorted(day_map.values(), key=lambda x: x["date"], reverse=True)[:5]
  latest = sorted_days[0]
  foreign_5d = sum(d["foreign_net"] for d in sorted_days)
  inst_5d = sum(d["institution_net"] for d in sorted_days)
  return {
      "source": "Naver Finance",
      "as_of": latest["date"],
      "days_count": len(sorted_days),
      "foreign_net_latest": latest["foreign_net"],
      "institution_net_latest": latest["institution_net"],
      "foreign_net_5d": foreign_5d,
      "institution_net_5d": inst_5d,
  }


def fetch_quote(item):
  ticker_code = item["ticker"]
  market = item["market"]
  is_etf = ticker_code in DART_ETF_CODES
  currency = item.get("currency") or (
      "USD" if market == "US" else "POINTS" if market == "INDEX" else "KRW"
  )

  try:
    yf_ticker = yf.Ticker(item["symbol"])
    history = yf_ticker.history(
        period="1mo", interval="1d", auto_adjust=False
    )
    closes = history["Close"].dropna()
    if closes.empty:
      raise ValueError("시세 데이터 없음")

    price = float(closes.iloc[-1])
    previous = float(closes.iloc[-2]) if len(closes) > 1 else price

    volumes = history["Volume"].dropna() if "Volume" in history else None
    vol_ratio_20d = None
    latest_volume = None
    if volumes is not None and len(volumes) >= 2:
      latest_volume = int(volumes.iloc[-1])
      avg_20d = float(volumes.tail(20).mean())
      if avg_20d > 0:
        vol_ratio_20d = round((latest_volume / avg_20d) * 100, 1)

    flow_info = {
        "type": "INDEX" if market == "INDEX" else ("ETF" if is_etf else market),
        "latest_volume": latest_volume,
        "volume_ratio_20d": vol_ratio_20d,
    }

    if market == "KR" and not is_etf:
      flow_info.update({
          "source": "Naver Finance",
          "as_of": None,
          "days_count": 0,
          "foreign_net_latest": None,
          "institution_net_latest": None,
          "foreign_net_5d": None,
          "institution_net_5d": None,
      })
      kr_flow = fetch_naver_investor_flow(ticker_code)
      if kr_flow:
        flow_info.update(kr_flow)
      time.sleep(0.15)
    elif market == "US":
      try:
        info = yf_ticker.info or {}
        inst_held = info.get("institutionalPercentHeld")
        flow_info["source"] = "Yahoo Finance"
        flow_info["institutional_held_pct"] = (
            round(float(inst_held) * 100, 2)
            if inst_held is not None
            else None
        )
      except Exception:
        flow_info["source"] = "Yahoo Finance"
        flow_info["institutional_held_pct"] = None
    elif is_etf:
      flow_info["source"] = "Yahoo Finance (Volume)"

    return {
        **item,
        "price": round(price, 4),
        "change": round(price - previous, 4),
        "change_percent": (
            round((price - previous) / previous * 100, 4) if previous else 0
        ),
        "currency": currency,
        "as_of": str(closes.index[-1].date()),
        "flow": flow_info,
        "error": None,
    }
  except Exception as exc:
    print(f'시세 조회 실패: {item["name"]} ({item["symbol"]}): {exc}')
    return {
        **item,
        "price": None,
        "change": None,
        "change_percent": None,
        "currency": currency,
        "as_of": None,
        "flow": None,
        "error": str(exc),
    }


def fetch_market_indices():
  return [
      fetch_quote({**item, "ticker": item["symbol"], "market": "INDEX"})
      for item in MARKETS
  ]


def parse_pub_date(raw_date):
  if not raw_date:
    return None
  raw_date = raw_date.strip()
  try:
    dt = parsedate_to_datetime(raw_date)
    if dt.tzinfo is None:
      dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST)
  except Exception:
    pass
  for fmt in (
      "%Y-%m-%dT%H:%M:%S%z",
      "%Y-%m-%dT%H:%M:%SZ",
      "%Y-%m-%d %H:%M:%S",
  ):
    try:
      dt = datetime.strptime(raw_date, fmt)
      if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
      return dt.astimezone(KST)
    except Exception:
      continue
  return None


def parse_rss_xml(url, default_source="뉴스", limit=10):
  cutoff = now_kst() - timedelta(days=7)
  try:
    request = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            )
        },
    )
    with urlopen(request, timeout=25) as response:
      root = ET.fromstring(response.read())

    entries = []
    for item in root.findall(".//item"):
      title = clean_html(item.findtext("title", ""))
      link = (item.findtext("link") or "").strip()
      source_node = item.find("source")
      source = clean_html(
          source_node.text
          if (source_node is not None and source_node.text)
          else default_source
      )
      description = clean_html(item.findtext("description", ""))
      published_raw = (
          item.findtext("pubDate")
          or item.findtext("{http://purl.org/dc/elements/1.1/}date")
          or ""
      )

      pub_dt = parse_pub_date(published_raw)
      if pub_dt is not None and pub_dt < cutoff:
        continue

      formatted_date = (
          pub_dt.strftime("%Y-%m-%d %H:%M")
          if pub_dt
          else now_kst().strftime("%Y-%m-%d %H:%M")
      )

      if title and link:
        entries.append({
            "title": title,
            "source_url": link,
            "source": source,
            "description": description,
            "published_at": formatted_date,
            "_sort_ts": pub_dt.timestamp() if pub_dt else now_kst().timestamp(),
        })

    entries.sort(key=lambda x: x["_sort_ts"], reverse=True)
    return entries[:limit]
  except Exception as exc:
    print(f"RSS 조회 실패 ({default_source} / {url[:45]}...): {exc}")
    return []


def detect_related_tickers(title, description, base_related):
  if base_related:
    return base_related
  text = f"{title} {description}".lower()
  matched = []
  for ticker, keywords in TICKER_KEYWORDS.items():
    if any(kw in text for kw in keywords):
      matched.append(ticker)
  return matched


def fetch_news():
  google_searches = [
      ("global stock market S&P 500 Nasdaq", "세계증시·경제", "글로벌", []),
      (
          "Fed interest rates inflation currency",
          "세계증시·경제",
          "글로벌",
          [],
      ),
      (
          "POSCO Holdings OR POSCO홀딩스 주가",
          "보유종목 뉴스",
          "한국",
          ["005490"],
      ),
      ("SK hynix OR SK하이닉스 반도체", "보유종목 뉴스", "한국", ["000660"]),
      ("IonQ OR 아이온큐 주가", "보유종목 뉴스", "미국", ["IONQ"]),
      ("2차전지 OR 리튬 배터리 주가", "보유종목 뉴스", "한국", ["364980"]),
      (
          "명신산업 OR 선바이오 OR 두산퓨얼셀",
          "보유종목 뉴스",
          "한국",
          ["009900", "067370", "336260"],
      ),
      (
          "우주항공 ETF OR AI 빅테크 증시",
          "보유종목 뉴스",
          "글로벌",
          ["0131V0", "493810"],
      ),
  ]

  raw_articles, seen_urls, seen_titles = [], set(), set()

  def add_entry(entry, category, region, base_related):
    url = entry["source_url"]
    norm_title = re.sub(r"\W+", "", entry["title"].lower())[:35]
    if url in seen_urls or (norm_title and norm_title in seen_titles):
      return
    seen_urls.add(url)
    if norm_title:
      seen_titles.add(norm_title)

    related = detect_related_tickers(
        entry["title"], entry["description"], base_related
    )
    final_category = "보유종목 뉴스" if related else category

    raw_articles.append({
        "title": entry["title"],
        "category": final_category,
        "keyword": "보유종목" if related else "세계시장",
        "region": region,
        "media": entry["source"],
        "date": entry["published_at"],
        "summary1": entry["title"],
        "summary2": (
            entry["description"]
            or "기사 원문을 열어 세부 내용을 확인하세요."
        ),
        "summary3": (
            "최근 7일 이내 보도된 최신 기사입니다. 원문에서 세부 사실관계와"
            " 맥락을 확인하세요."
        ),
        "insight": (
            "관련 보유 종목 또는 시장 동향 뉴스입니다. 투자 판단 전 원문과"
            " 공시를 확인하세요."
        ),
        "source_url": url,
        "related_tickers": related,
        "scraped": False,
        "_sort_ts": entry["_sort_ts"],
    })

  for query, category, region, related in google_searches:
    rss_url = "https://news.google.com/rss/search?" + urlencode(
        {"q": f"{query} when:7d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    )
    for entry in parse_rss_xml(rss_url, default_source="Google 뉴스", limit=4):
      add_entry(entry, category, region, related)

  for feed in DIRECT_RSS_FEEDS:
    for entry in parse_rss_xml(
        feed["url"], default_source=feed["name"], limit=5
    ):
      add_entry(entry, feed["category"], feed["region"], [])

  raw_articles.sort(key=lambda x: x["_sort_ts"], reverse=True)
  articles = []
  for idx, item in enumerate(raw_articles[:30], start=1):
    item.pop("_sort_ts", None)
    articles.append({"id": idx, **item})
  return articles


def fetch_dart_disclosures():
  api_key = os.getenv("OPEN_DART_API_KEY")
  if not api_key:
    print("OPEN_DART_API_KEY 미설정: 공시 수집을 건너뜁니다.")
    return []
  try:
    corp_url = "https://opendart.fss.or.kr/api/corpCode.xml?" + urlencode(
        {"crtfc_key": api_key}
    )
    request = Request(
        corp_url, headers={"User-Agent": "WFI-Portfolio-Briefing/1.0"}
    )
    with urlopen(request, timeout=40) as response:
      archive = zipfile.ZipFile(BytesIO(response.read()))
    xml_name = next(
        name for name in archive.namelist() if name.endswith(".xml")
    )
    root = ET.fromstring(archive.read(xml_name))
    code_map = {}
    for node in root.findall("list"):
      stock_code = (node.findtext("stock_code") or "").strip()
      corp_code = (node.findtext("corp_code") or "").strip()
      if stock_code and corp_code:
        code_map[stock_code] = corp_code
  except Exception as exc:
    print(f"DART 기업코드 목록 조회 실패: {exc}")
    return []

  start_date = (now_kst() - timedelta(days=14)).strftime("%Y%m%d")
  end_date = now_kst().strftime("%Y%m%d")
  disclosures = []
  for holding in HOLDINGS:
    if holding["market"] != "KR" or holding["ticker"] in DART_ETF_CODES:
      continue
    corp_code = code_map.get(holding["ticker"])
    if not corp_code:
      continue
    try:
      result = fetch_json(
          "https://opendart.fss.or.kr/api/list.json",
          {
              "crtfc_key": api_key,
              "corp_code": corp_code,
              "bgn_de": start_date,
              "end_de": end_date,
              "page_count": 100,
              "sort": "date",
              "sort_mth": "desc",
          },
      )
      if result.get("status") not in ("000", "013"):
        print(f'DART 응답: {holding["name"]}: {result.get("message")}')
        continue
      for row in result.get("list", []):
        receipt_no = row.get("rcept_no", "")
        disclosures.append({
            "company": holding["name"],
            "ticker": holding["ticker"],
            "title": row.get("report_nm", ""),
            "date": row.get("rcept_dt", ""),
            "source_url": (
                f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt_no}"
            ),
            "receipt_no": receipt_no,
        })
      time.sleep(0.15)
    except Exception as exc:
      print(f'DART 공시 조회 실패: {holding["name"]}: {exc}')
  disclosures.sort(key=lambda item: item["date"], reverse=True)
  return disclosures[:50]


def main():
  updated_at = now_kst().strftime("%Y-%m-%d %H:%M KST")
  portfolio = {
      "updated_at": updated_at,
      "indices": fetch_market_indices(),
      "holdings": [fetch_quote(holding) for holding in HOLDINGS],
  }
  news = {"updated_at": updated_at, "articles": fetch_news()}
  dart_key_configured = bool(os.getenv("OPEN_DART_API_KEY"))
  disclosures = {
      "updated_at": updated_at,
      "configured": dart_key_configured,
      "items": fetch_dart_disclosures(),
  }
  for filename, data in (
      ("portfolio.json", portfolio),
      ("news.json", news),
      ("disclosures.json", disclosures),
  ):
    with open(filename, "w", encoding="utf-8") as file:
      json.dump(data, file, ensure_ascii=False, indent=2)
    print(f"{filename} 저장 완료")


if __name__ == "__main__":
  main()
