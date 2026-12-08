from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from io import BytesIO
import json
import os
from pathlib import Path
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

ANCHOR_FILE = Path("portfolio.json")
if os.getenv("FORCE_UPDATE") != "1" and ANCHOR_FILE.exists():
  try:
    last_str = json.loads(ANCHOR_FILE.read_text(encoding="utf-8")).get(
        "updated_at", ""
    )
    last_dt = datetime.strptime(
        last_str.replace(" KST", ""), "%Y-%m-%d %H:%M"
    ).replace(tzinfo=KST)
    if (datetime.now(KST) - last_dt).total_seconds() < 7200:
      raise SystemExit(0)
  except SystemExit:
    raise
  except Exception:
    pass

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
        "category": "세계 증시동향",
        "region": "한국",
    },
    {
        "name": "한국경제 국제",
        "url": "https://www.hankyung.com/feed/international",
        "category": "세계 증시동향",
        "region": "글로벌",
    },
    {
        "name": "매일경제 증권",
        "url": "https://www.mk.co.kr/rss/50200011/",
        "category": "세계 증시동향",
        "region": "한국",
    },
    {
        "name": "매일경제 경제",
        "url": "https://www.mk.co.kr/rss/30100041/",
        "category": "세계 증시동향",
        "region": "한국",
    },
    {
        "name": "연합인포맥스",
        "url": "https://news.einfomax.co.kr/rss/allArticle.xml",
        "category": "세계 증시동향",
        "region": "한국",
    },
    {
        "name": "CNBC Top News",
        "url": (
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"
        ),
        "category": "세계 증시동향",
        "region": "미국",
    },
    {
        "name": "CNBC Finance",
        "url": (
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"
        ),
        "category": "세계 증시동향",
        "region": "미국",
    },
    {
        "name": "MarketWatch",
        "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        "category": "세계 증시동향",
        "region": "미국",
    },
]

# 순수 정치·사법·탄핵 공방 문구 (단독 등장 + 경제/시장 신호 부재 시에만 제외)
POLITICAL_CLASH_PHRASES = [
    "사법부 탄압",
    "재판 재개",
    "탄핵소추",
    "탄핵 추진",
    "탄핵 강행",
    "탄핵 반대",
    "원내대표",
    "비대위원장",
    "법제사법위",
    "법사위",
    "인사청문회",
    "대법원장",
    "파기환송심",
    "항소심",
]

# 경제·증시·산업·종목 신호가 있으면 정치 언급이 섞여도 살리기 위한 키워드
ECONOMIC_MARKET_SIGNALS = [
    "증시",
    "코스피",
    "코스닥",
    "나스닥",
    "s&p",
    "다우",
    "주가",
    "주식",
    "채권",
    "국채",
    "금리",
    "연준",
    "fed",
    "fomc",
    "환율",
    "달러",
    "원화",
    "실적",
    "영업이익",
    "순이익",
    "매출",
    "수주",
    "투자",
    "공장",
    "수출",
    "수입",
    "관세",
    "무역",
    "세제",
    "예산",
    "기금",
    "반도체",
    "철강",
    "배터리",
    "2차전지",
    "리튬",
    "바이오",
    "수소",
    "연료전지",
    "우주항공",
    "방산",
    "ai",
    "인공지능",
    "원자재",
    "유가",
    "원유",
    "etf",
    "펀드",
    "배당",
    "공시",
    "m&a",
]

# 보유종목 자체와 직접 연관된 키워드
TICKER_DIRECT_KEYWORDS = {
    "005490": ["posco holdings", "posco홀딩스", "포스코홀딩스"],
    "000660": ["sk hynix", "sk하이닉스", "하이닉스"],
    "IONQ": ["ionq", "아이온큐"],
    "364980": ["tiger 2차전지top10", "2차전지top10"],
    "009900": ["명신산업"],
    "067370": ["선바이오"],
    "336260": ["두산퓨얼셀"],
    "0131V0": ["1q 미국우주항공테크", "미국우주항공테크"],
    "493810": ["tiger 미국ai빅테크10", "미국ai빅테크10"],
    "453850": ["ace 미국30년국채액티브", "미국30년국채액티브"],
}

# 보유종목이 속한 전체 섹터·밸류체인·업종 키워드
HOLDING_SECTOR_KEYWORDS = [
    "posco",
    "포스코",
    "철강",
    "열연",
    "후판",
    "수산화리튬",
    "양극재",
    "음극재",
    "2차전지",
    "리튬",
    "배터리",
    "lithium",
    "battery",
    "ess",
    "반도체",
    "hbm",
    "파운드리",
    "메모리",
    "ddr5",
    "semiconductor",
    "양자컴퓨터",
    "양자암호",
    "quantum",
    "자동차부품",
    "차체",
    "전기차",
    "ev",
    "바이오",
    "peg",
    "신약",
    "임상",
    "의약품",
    "수소연료전지",
    "연료전지",
    "수소",
    "fuel cell",
    "우주항공",
    "방산",
    "위성",
    "발사체",
    "aerospace",
    "space",
    "ai",
    "인공지능",
    "빅테크",
    "엔비디아",
    "nvidia",
    "클라우드",
    "미국채",
    "30년물",
    "국채금리",
    "채권",
    "treasury",
]


def has_economic_signal(text_lower):
  if any(sig.lower() in text_lower for sig in ECONOMIC_MARKET_SIGNALS):
    return True
  for holding in HOLDINGS:
    name = str(holding.get("name", "")).strip().lower()
    if name and len(name) >= 2 and name in text_lower:
      return True
  for keywords in TICKER_DIRECT_KEYWORDS.values():
    if any(kw.lower() in text_lower for kw in keywords):
      return True
  return False


def is_noise_political_clash(title, description=""):
  text_lower = f"{title} {description}".lower()
  has_clash = any(
      phrase.lower() in text_lower for phrase in POLITICAL_CLASH_PHRASES
  )
  if not has_clash:
    return False
  return not has_economic_signal(text_lower)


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


def parse_float_val(val):
  if isinstance(val, bool) or val is None:
    return None
  if isinstance(val, (int, float)):
    return float(val)
  cleaned = re.sub(r"[^0-9.\-]", "", str(val).strip())
  if not cleaned or cleaned in (".", "-"):
    return None
  try:
    return float(cleaned)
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


def fetch_kr_short_and_credit(ticker):
  """국내 종목(6자리)의 공매도·신용융자 관련 수치를 조회합니다."""
  short_info = {"volume": None, "ratio": None, "source": "Naver Finance"}
  credit_info = {"balance": None, "rate": None, "source": "Naver Finance"}

  # 1) 모바일 종목 integration API 시도
  try:
    int_url = f"https://m.stock.naver.com/api/stock/{ticker}/integration"
    req = Request(
        int_url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": f"https://m.stock.naver.com/domestic/stock/{ticker}/total",
        },
    )
    with urlopen(req, timeout=15) as resp:
      data = json.loads(resp.read().decode("utf-8"))

    raw_text = json.dumps(data, ensure_ascii=False)
    m_rate = re.search(
        r'"(?:creditRatio|creditRate|crdRate|신용비율)"\s*:\s*"?([0-9]+(?:\.[0-9]+)?)"?',
        raw_text,
        flags=re.I,
    )
    if m_rate:
      credit_info["rate"] = parse_float_val(m_rate.group(1))

    m_short_vol = re.search(
        r'"(?:shortSellingVolume|shortSellVol|shortVol|공매도량)"\s*:\s*"?([0-9,]+)"?',
        raw_text,
        flags=re.I,
    )
    if m_short_vol:
      short_info["volume"] = parse_signed_int(m_short_vol.group(1))

    m_short_ratio = re.search(
        r'"(?:shortSellingRatio|shortSellRate|shortRatio|공매도비중)"\s*:\s*"?([0-9]+(?:\.[0-9]+)?)"?',
        raw_text,
        flags=re.I,
    )
    if m_short_ratio:
      short_info["ratio"] = parse_float_val(m_short_ratio.group(1))
  except Exception:
    pass

  # 2) 웹 종목 메인 페이지 텍스트 보완 파싱
  if credit_info["rate"] is None or short_info["volume"] is None:
    try:
      main_url = f"https://finance.naver.com/item/main.naver?code={ticker}"
      req = Request(
          main_url,
          headers={
              "User-Agent": (
                  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36"
              )
          },
      )
      with urlopen(req, timeout=15) as resp:
        html_text = decode_bytes(resp.read())

      plain = clean_html(html_text)
      if credit_info["rate"] is None:
        m_c = re.search(r"신용비율\s*([0-9]+(?:\.[0-9]+)?)\s*%?", plain)
        if m_c:
          credit_info["rate"] = parse_float_val(m_c.group(1))

      if short_info["volume"] is None:
        m_s = re.search(
            r"공매도[^\d]{0,15}([0-9,]+)",
            plain,
        )
        if m_s:
          short_info["volume"] = parse_signed_int(m_s.group(1))
    except Exception as exc:
      print(f"공매도/신용 조회 실패 ({ticker}): {exc}")

  has_short = short_info["volume"] is not None or short_info["ratio"] is not None
  has_credit = (
      credit_info["balance"] is not None or credit_info["rate"] is not None
  )

  return (
      short_info if has_short else None,
      credit_info if has_credit else None,
  )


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


def fetch_naver_basic_quote(ticker):
  url = f"https://m.stock.naver.com/api/stock/{ticker}/basic"
  headers = {
      "User-Agent": "Mozilla/5.0",
      "Referer": f"https://m.stock.naver.com/domestic/stock/{ticker}/total",
  }
  try:
    req = Request(url, headers=headers)
    with urlopen(req, timeout=15) as resp:
      data = json.loads(resp.read().decode("utf-8"))
    price = parse_signed_int(data.get("closePrice"))
    change = parse_signed_int(data.get("compareToPreviousClosePrice"))
    ratio = float(str(data.get("fluctuationsRatio", "0")).replace(",", ""))
    traded_at = (data.get("localTradedAt") or "")[:10]
    if price is not None:
      return {
          "price": float(price),
          "change": float(change or 0),
          "change_percent": round(ratio, 4),
          "as_of": traded_at or now_kst().strftime("%Y-%m-%d"),
      }
  except Exception as exc:
    print(f"네이버 시세 조회 실패 ({ticker}): {exc}")
  return None


def _decode_js_string(raw_str):
  try:
    return json.loads(f'"{raw_str}"')
  except Exception:
    text = raw_str.replace('\\"', '"').replace("\\/", "/")
    text = re.sub(
        r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text
    )
    return text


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


def extract_flow_from_scripts(html_text, ticker):
  day_map = {}
  script_chunks = re.findall(
      r"<script[^>]*>(.*?)</script>", html_text, flags=re.S | re.I
  )

  decoded_payloads = []
  for chunk in script_chunks:
    for m in re.finditer(
        r"self\.__next_f\.push\(\[\s*\d+\s*,\s*\"((?:\\.|[^\"\\])*)\"\s*\]\)",
        chunk,
        flags=re.S,
    ):
      decoded_payloads.append(_decode_js_string(m.group(1)))

  combined_stream = (
      "\n".join(decoded_payloads)
      if decoded_payloads
      else "\n".join(script_chunks)
  )

  for obj_match in re.finditer(r"\{[^{}]{10,1200}\}", combined_stream):
    candidate = obj_match.group(0)
    if not re.search(r"20\d{2}[.\-/]?\d{2}[.\-/]?\d{2}", candidate):
      continue
    if not re.search(
        r"frgn|foreign|org|inst|순매수|외국인|기관", candidate, flags=re.I
    ):
      continue
    try:
      parsed = json.loads(candidate)
      _walk_json_for_days(parsed, day_map)
    except Exception:
      pass

  if day_map:
    return day_map, combined_stream

  foreign_patterns = [
      r'(?:frgn\w*|foreign\w*|외국인\w*)[^}\n]{0,80}?(?:net\w*|pure\w*|buy\w*|순매수)[^}\n]{0,25}?[:=]\s*["\']?([+\-−]?[\d,]+)',
  ]
  inst_patterns = [
      r'(?:org\w*|inst\w*|기관\w*)[^}\n]{0,80}?(?:net\w*|pure\w*|buy\w*|순매수)[^}\n]{0,25}?[:=]\s*["\']?([+\-−]?[\d,]+)',
  ]

  for dm in re.finditer(
      r'["\']?(20\d{2}[.\-/]\d{2}[.\-/]\d{2}|20\d{6})["\']?', combined_stream
  ):
    d_str = normalize_date_str(dm.group(1))
    if not d_str or d_str in day_map:
      continue
    window = combined_stream[
        max(0, dm.start() - 300) : min(len(combined_stream), dm.end() + 400)
    ]

    f_val = None
    for pat in foreign_patterns:
      fm = re.search(pat, window, flags=re.I)
      if fm:
        f_val = parse_signed_int(fm.group(1))
        if f_val is not None:
          break

    i_val = None
    for pat in inst_patterns:
      im = re.search(pat, window, flags=re.I)
      if im:
        i_val = parse_signed_int(im.group(1))
        if i_val is not None:
          break

    if f_val is not None or i_val is not None:
      day_map[d_str] = {
          "date": d_str,
          "institution_net": i_val if i_val is not None else 0,
          "foreign_net": f_val if f_val is not None else 0,
      }

  return day_map, combined_stream


def fetch_naver_investor_flow(ticker):
  url = f"https://m.stock.naver.com/domestic/stock/{ticker}/investor"
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
          "Mobile/15E148 Safari/604.1"
      ),
      "Referer": f"https://m.stock.naver.com/domestic/stock/{ticker}/total",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
  }

  try:
    req = Request(url, headers=headers)
    with urlopen(req, timeout=20) as resp:
      html_text = decode_bytes(resp.read())

    day_map, stream_text = extract_flow_from_scripts(html_text, ticker)
    if not day_map:
      table_days = extract_flow_from_html_table(html_text)
      for d in table_days:
        day_map[d["date"]] = d

    if not day_map:
      return None

    sorted_days = sorted(
        day_map.values(), key=lambda x: x["date"], reverse=True
    )[:5]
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
  except Exception as exc:
    print(f"수급 조회 실패 ({ticker}): {exc}")
    return None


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
    as_of_str = str(closes.index[-1].date())
    change_val = round(price - previous, 4)
    change_pct_val = (
        round((price - previous) / previous * 100, 4) if previous else 0
    )

    if market == "KR":
      naver_q = fetch_naver_basic_quote(ticker_code)
      if naver_q:
        price = naver_q["price"]
        change_val = naver_q["change"]
        change_pct_val = naver_q["change_percent"]
        as_of_str = naver_q["as_of"]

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

    short_info = None
    credit_info = None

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

      short_info, credit_info = fetch_kr_short_and_credit(ticker_code)
      if short_info:
        flow_info["short_selling"] = short_info
      if credit_info:
        flow_info["credit_balance"] = credit_info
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
        "change": change_val,
        "change_percent": change_pct_val,
        "currency": currency,
        "as_of": as_of_str,
        "flow": flow_info,
        "short_selling": short_info,
        "credit_balance": credit_info,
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
        "short_selling": None,
        "credit_balance": None,
        "error": str(exc),
    }


def fetch_candles_for_holdings(
    holdings, quotes, out_path="candles.json", max_bars=140
):
  path = Path(out_path)
  existing = {}
  if path.exists():
    try:
      existing = json.loads(path.read_text(encoding="utf-8")) or {}
    except Exception:
      existing = {}

  quote_by_ticker = {
      str(q.get("ticker", "")).strip(): q
      for q in (quotes or [])
      if q and q.get("ticker")
  }
  today_kst_str = now_kst().strftime("%Y-%m-%d")

  result = {}
  for holding in holdings:
    ticker = str(holding.get("ticker", "")).strip()
    symbol = str(holding.get("symbol", "")).strip()
    if not ticker or not symbol:
      continue

    by_date = {
        b["time"]: b
        for b in (existing.get(ticker) or [])
        if isinstance(b, dict) and b.get("time")
    }

    try:
      hist = yf.Ticker(symbol).history(
          period="6mo", interval="1d", auto_adjust=False
      )
      if hist is not None and not hist.empty:
        for idx, row in hist.iterrows():
          close_val = row.get("Close")
          if close_val is None or close_val != close_val:
            continue
          open_val = row.get("Open")
          high_val = row.get("High")
          low_val = row.get("Low")
          vol_val = row.get("Volume")
          d_str = str(idx.date())
          c_num = float(close_val)
          by_date[d_str] = {
              "time": d_str,
              "open": float(open_val) if open_val == open_val else c_num,
              "high": float(high_val) if high_val == high_val else c_num,
              "low": float(low_val) if low_val == low_val else c_num,
              "close": c_num,
              "volume": float(vol_val) if vol_val == vol_val else 0.0,
          }
    except Exception as exc:
      print(f"일봉 조회 실패 ({holding.get('name', ticker)} / {symbol}): {exc}")

    q = quote_by_ticker.get(ticker)
    if q and q.get("price") is not None:
      bar_date = q.get("as_of") or today_kst_str
      p_num = float(q["price"])
      vol_num = (
          float(q["flow"]["latest_volume"])
          if (q.get("flow") and q["flow"].get("latest_volume") is not None)
          else 0.0
      )
      short_vol = None
      if isinstance(q.get("short_selling"), dict):
        short_vol = q["short_selling"].get("volume")
      credit_bal = None
      if isinstance(q.get("credit_balance"), dict):
        credit_bal = q["credit_balance"].get("balance")

      prev_bar = by_date.get(bar_date)
      if prev_bar:
        prev_bar["close"] = p_num
        prev_bar["high"] = max(float(prev_bar.get("high", p_num)), p_num)
        prev_bar["low"] = min(float(prev_bar.get("low", p_num)), p_num)
        if vol_num > 0:
          prev_bar["volume"] = vol_num
        if short_vol is not None:
          prev_bar["short_volume"] = short_vol
        if credit_bal is not None:
          prev_bar["credit_balance"] = credit_bal
      else:
        new_bar = {
            "time": bar_date,
            "open": p_num,
            "high": p_num,
            "low": p_num,
            "close": p_num,
            "volume": vol_num,
        }
        if short_vol is not None:
          new_bar["short_volume"] = short_vol
        if credit_bal is not None:
          new_bar["credit_balance"] = credit_bal
        by_date[bar_date] = new_bar

    sorted_bars = sorted(by_date.values(), key=lambda x: x["time"])
    result[ticker] = sorted_bars[-max_bars:]

  return result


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

      if title and link and not is_noise_political_clash(title, description):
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
  text = f"{title} {description}".lower()
  matched = list(base_related or [])

  for holding in HOLDINGS:
    ticker = str(holding.get("ticker", "")).strip().upper()
    name = str(holding.get("name", "")).strip().lower()
    if (
        ticker
        and len(ticker) >= 2
        and ticker.lower() in text
        and ticker not in matched
    ):
      matched.append(ticker)
    if name and len(name) >= 2 and name in text and ticker not in matched:
      matched.append(ticker)

  for ticker, keywords in TICKER_DIRECT_KEYWORDS.items():
    if any(kw.lower() in text for kw in keywords) and ticker not in matched:
      matched.append(ticker)

  return matched


def is_direct_holding_article(title, description, related_tickers):
  if related_tickers:
    return True
  text = f"{title} {description}".lower()
  for keywords in TICKER_DIRECT_KEYWORDS.values():
    if any(kw.lower() in text for kw in keywords):
      return True
  for holding in HOLDINGS:
    name = str(holding.get("name", "")).strip().lower()
    if name and len(name) >= 2 and name in text:
      return True
  return False


def classify_news_category(title, description, query_category, related_tickers):
  text = f"{title} {description}".lower()

  if is_direct_holding_article(title, description, related_tickers):
    return "보유종목"

  sector_hits = sum(
      1 for kw in HOLDING_SECTOR_KEYWORDS if kw.lower() in text
  )
  if query_category == "보유종목 섹터뉴스" or sector_hits >= 1:
    return "보유종목 섹터뉴스"

  return "세계 증시동향"


def fetch_news():
  google_searches = [
      ("POSCO홀딩스 OR POSCO Holdings 주가", "보유종목", "한국", ["005490"]),
      ("SK하이닉스 OR SK hynix 실적 주가", "보유종목", "한국", ["000660"]),
      ("아이온큐 OR IonQ 실적 주가", "보유종목", "미국", ["IONQ"]),
      (
          "명신산업 OR 선바이오 OR 두산퓨얼셀 주가",
          "보유종목",
          "한국",
          ["009900", "067370", "336260"],
      ),
      (
          "철강 OR 2차전지 OR 리튬 수주 실적 전망",
          "보유종목 섹터뉴스",
          "한국",
          [],
      ),
      (
          "반도체 HBM OR 양자컴퓨터 OR AI 빅테크 산업",
          "보유종목 섹터뉴스",
          "글로벌",
          [],
      ),
      (
          "우주항공 OR 수소연료전지 OR 미국 30년 국채금리",
          "보유종목 섹터뉴스",
          "글로벌",
          [],
      ),
      (
          "골드만삭스 OR JP모건 OR 모건스탠리 증시 전망",
          "세계 증시동향",
          "글로벌",
          [],
      ),
      (
          "FOMC 연준 Fed 금리 점도표 파월 워시 통화정책",
          "세계 증시동향",
          "미국",
          [],
      ),
      (
          "월가 증권사 이코노미스트 글로벌 증시 채권 전망",
          "세계 증시동향",
          "글로벌",
          [],
      ),
  ]

  raw_articles, seen_urls, seen_titles = [], set(), set()

  def add_entry(entry, category, region, base_related):
    if is_noise_political_clash(
        entry.get("title", ""), entry.get("description", "")
    ):
      return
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
    final_category = classify_news_category(
        entry["title"], entry["description"], category, related
    )

    raw_articles.append({
        "title": entry["title"],
        "category": final_category,
        "keyword": final_category,
        "region": region,
        "media": entry["source"],
        "date": entry["published_at"],
        "summary1": entry["title"],
        "summary2": (
            entry["description"] or "기사 원문을 열어 세부 내용을 확인하세요."
        ),
        "summary3": (
            "최근 7일 이내 보도된 최신 기사입니다. 원문에서 세부 사실관계와"
            " 맥락을 확인하세요."
        ),
        "insight": (
            f"[{final_category}] 관련 동향입니다. 투자 판단 전 원문과"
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
  for idx, item in enumerate(raw_articles[:36], start=1):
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
  holdings_quotes = [fetch_quote(holding) for holding in HOLDINGS]
  portfolio = {
      "updated_at": updated_at,
      "indices": fetch_market_indices(),
      "holdings": holdings_quotes,
  }
  candles = fetch_candles_for_holdings(
      HOLDINGS, holdings_quotes, out_path="candles.json"
  )
  news = {"updated_at": updated_at, "articles": fetch_news()}
  dart_key_configured = bool(os.getenv("OPEN_DART_API_KEY"))
  disclosures = {
      "updated_at": updated_at,
      "configured": dart_key_configured,
      "items": fetch_dart_disclosures(),
  }
  for filename, data in (
      ("portfolio.json", portfolio),
      ("candles.json", candles),
      ("news.json", news),
      ("disclosures.json", disclosures),
  ):
    with open(filename, "w", encoding="utf-8") as file:
      json.dump(data, file, ensure_ascii=False, indent=2)
    print(f"{filename} 저장 완료")


if __name__ == "__main__":
  main()
