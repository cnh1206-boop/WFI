import json
from pathlib import Path
import sys
import time

from PyQt5.QtCore import QEventLoop
from PyQt5.QtWidgets import QApplication
from kiwoom.kiwoom import Kiwoom  # 프로젝트에 맞는 Kiwoom 래퍼 경로로 조정


PORTFOLIO_PATH = Path("portfolio.json")
ETF_TICKERS = {"453850", "364980", "0131V0", "493810", "0177N0", "360750", "458730"}


def _to_int(val):
  if val is None:
    return None
  s = str(val).strip().replace(",", "").replace("+", "")
  if not s or s in ("-", "--"):
    return None
  try:
    return int(float(s))
  except ValueError:
    return None


def _to_float(val):
  if val is None:
    return None
  s = str(val).strip().replace(",", "").replace("%", "").replace("+", "")
  if not s or s in ("-", "--"):
    return None
  try:
    return float(s)
  except ValueError:
    return None


class CreditShortFetcher:

  def __init__(self, kiwoom):
    self.kw = kiwoom
    self._tr_data = {}
    self._loop = None
    self.kw.ocx.OnReceiveTrData.connect(self._on_receive_tr_data)

  def _on_receive_tr_data(
      self, screen_no, rqname, trcode, record_name, prev_next
  ):
    rows = []
    cnt = self.kw.ocx.GetRepeatCnt(trcode, record_name)
    for i in range(max(cnt, 1)):
      if trcode == "OPT10014":  # 공매도추이
        rows.append({
            "date": self.kw.ocx.GetCommData(trcode, record_name, i, "일자").strip(),
            "volume": _to_int(
                self.kw.ocx.GetCommData(trcode, record_name, i, "공매도량")
            ),
            "ratio": _to_float(
                self.kw.ocx.GetCommData(trcode, record_name, i, "공매도비중")
            ),
        })
      elif trcode == "OPT10013":  # 신용매매동향
        rows.append({
            "date": self.kw.ocx.GetCommData(trcode, record_name, i, "일자").strip(),
            "balance": _to_int(
                self.kw.ocx.GetCommData(trcode, record_name, i, "신용잔고")
            ),
            "rate": _to_float(
                self.kw.ocx.GetCommData(trcode, record_name, i, "신용잔고율")
            ),
        })
    self._tr_data = rows
    if self._loop and self._loop.isRunning():
      self._loop.exit()

  def query_tr(self, rqname, trcode, inputs, screen_no="0101"):
    self._tr_data = []
    for k, v in inputs.items():
      self.kw.ocx.SetInputValue(k, v)
    self._loop = QEventLoop()
    self.kw.ocx.CommRqData(rqname, trcode, 0, screen_no)
    self._loop.exec_()
    return self._tr_data

  def fetch_for_ticker(self, ticker):
    short_rows = self.query_tr(
        f"short_{ticker}",
        "OPT10014",
        {"종목코드": ticker, "시간구분": "1", "시작일자": "", "종료일자": ""},
        screen_no="0102",
    )
    time.sleep(0.25)

    credit_rows = self.query_tr(
        f"credit_{ticker}",
        "OPT10013",
        {"종목코드": ticker, "기준일자": "", "조회구분": "2"},
        screen_no="0103",
    )
    time.sleep(0.25)

    latest_short = next(
        (r for r in short_rows if r.get("volume") is not None or r.get("ratio") is not None),
        None,
    )
    latest_credit = next(
        (r for r in credit_rows if r.get("balance") is not None or r.get("rate") is not None),
        None,
    )

    short_info = (
        {
            "volume": latest_short["volume"],
            "ratio": latest_short["ratio"],
            "as_of": latest_short.get("date") or None,
            "source": "Kiwoom OPT10014",
        }
        if latest_short
        else None
    )

    credit_info = (
        {
            "balance": latest_credit["balance"],
            "rate": latest_credit["rate"],
            "as_of": latest_credit.get("date") or None,
            "source": "Kiwoom OPT10013",
        }
        if latest_credit
        else None
    )

    return short_info, credit_info


def main():
  if not PORTFOLIO_PATH.exists():
    print("portfolio.json 파일이 없습니다.")
    return

  app = QApplication(sys.argv)
  kw = Kiwoom()
  kw.comm_connect()
  fetcher = CreditShortFetcher(kw)

  portfolio = json.loads(PORTFOLIO_PATH.read_text(encoding="utf-8"))
  for item in portfolio.get("holdings", []):
    ticker = str(item.get("ticker", "")).strip()
    if item.get("market") != "KR" or not ticker or ticker in ETF_TICKERS:
      continue
    short_info, credit_info = fetcher.fetch_for_ticker(ticker)
    if short_info:
      item["short_selling"] = short_info
      if isinstance(item.get("flow"), dict):
        item["flow"]["short_selling"] = short_info
    if credit_info:
      item["credit_balance"] = credit_info
      if isinstance(item.get("flow"), dict):
        item["flow"]["credit_balance"] = credit_info
    print(f"{item.get('name')} ({ticker}) -> 공매도: {short_info}, 신용: {credit_info}")

  PORTFOLIO_PATH.write_text(
      json.dumps(portfolio, ensure_ascii=False, indent=2), encoding="utf-8"
  )
  print("portfolio.json 공매도/신용융자 반영 완료")
  app.quit()


if __name__ == "__main__":
  main()
