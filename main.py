"""
Stock Agent - FastAPI Backend
Chạy: uvicorn main:app --reload --port 8000
"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import json

app = FastAPI(title="Stock Agent API", version="1.0.0")

# CORS - cho phép React frontend gọi vào
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Railway: cho phép mọi origin
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Helpers ──────────────────────────────────────────────────────────────────

def safe_float(val, default=0.0):
    try:
        return float(val) if val is not None else default
    except:
        return default

def safe_int(val, default=0):
    try:
        return int(val) if val is not None else default
    except:
        return default

# ── Routes ───────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok", "message": "Stock Agent API running"}


@app.get("/api/price-board")
def get_price_board(tickers: str = Query(..., description="Danh sách mã, phân cách bằng dấu phẩy")):
    """
    Bảng giá realtime nhiều mã.
    GET /api/price-board?tickers=VNM,FPT,VCB,HPG
    """
    try:
        from vnstock import Trading
        symbols = [t.strip().upper() for t in tickers.split(",") if t.strip()]
        if not symbols:
            raise HTTPException(400, "Cần ít nhất 1 mã")

        df = Trading(source="KBS").price_board(symbols)

        # Chuẩn hoá tên cột (vnstock 4.x dùng MultiIndex)
        if hasattr(df.columns, "levels"):
            df.columns = ["_".join(c).strip("_") for c in df.columns]
        df = df.reset_index()

        records = []
        for _, row in df.iterrows():
            r = row.to_dict()
            # Tìm các cột theo pattern vì tên cột có thể thay đổi
            def find(patterns):
                for k, v in r.items():
                    if any(p in str(k).lower() for p in patterns):
                        return v
                return None

            records.append({
                "ticker":        str(r.get("ticker", r.get("symbol", ""))).upper(),
                "price":         safe_float(find(["close", "match", "price"])),
                "change":        safe_float(find(["change_pct", "change_percent", "pct_change"])),
                "open":          safe_float(find(["open"])),
                "high":          safe_float(find(["high"])),
                "low":           safe_float(find(["low"])),
                "volume":        safe_int(find(["volume", "vol"])),
                "foreign_buy":   safe_int(find(["foreign_buy", "foreign_buy_vol"])),
                "foreign_sell":  safe_int(find(["foreign_sell", "foreign_sell_vol"])),
            })
        return {"data": records, "count": len(records)}

    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài. Chạy: pip install vnstock")
    except Exception as e:
        raise HTTPException(500, f"Lỗi lấy bảng giá: {str(e)}")


@app.get("/api/history/{ticker}")
def get_history(
    ticker: str,
    start: str = Query("2024-01-01", description="YYYY-MM-DD"),
    end:   str = Query(None,        description="YYYY-MM-DD, mặc định hôm nay"),
    interval: str = Query("d",     description="d / w / m"),
):
    """
    Lịch sử giá OHLCV.
    GET /api/history/VNM?start=2024-01-01&interval=d
    """
    try:
        from vnstock import Quote
        from datetime import date

        end_date = end or str(date.today())
        ticker = ticker.upper()

        df = Quote(symbol=ticker, source="KBS").history(
            start=start, end=end_date, interval=interval
        )
        if df is None or df.empty:
            raise HTTPException(404, f"Không có dữ liệu cho {ticker}")

        df = df.reset_index() if df.index.name == "time" else df
        df["time"] = df["time"].astype(str)

        records = df[["time", "open", "high", "low", "close", "volume"]].to_dict(orient="records")
        return {
            "ticker": ticker,
            "interval": interval,
            "count": len(records),
            "data": records,
        }

    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài")
    except Exception as e:
        raise HTTPException(500, f"Lỗi lịch sử giá: {str(e)}")


@app.get("/api/intraday/{ticker}")
def get_intraday(ticker: str, page_size: int = Query(500, le=5000)):
    """
    Dữ liệu giao dịch trong phiên (tick-by-tick).
    GET /api/intraday/VNM?page_size=500
    """
    try:
        from vnstock import Quote
        ticker = ticker.upper()
        df = Quote(symbol=ticker, source="KBS").intraday(
            symbol=ticker, page_size=page_size, show_log=False
        )
        if df is None or df.empty:
            return {"ticker": ticker, "data": [], "count": 0}

        df = df.reset_index(drop=True)
        records = df.to_dict(orient="records")
        return {"ticker": ticker, "count": len(records), "data": records}

    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài")
    except Exception as e:
        raise HTTPException(500, f"Lỗi intraday: {str(e)}")


@app.get("/api/financials/{ticker}")
def get_financials(
    ticker: str,
    period: str = Query("quarter", description="quarter / year"),
):
    """
    Báo cáo tài chính: income statement + balance sheet + ratios.
    GET /api/financials/VNM?period=quarter
    """
    try:
        from vnstock import Finance
        ticker = ticker.upper()
        fin = Finance(symbol=ticker, source="KBS")

        def to_records(df):
            if df is None or df.empty:
                return []
            df = df.reset_index(drop=True)
            return df.to_dict(orient="records")

        income  = to_records(fin.income_statement(period=period))
        balance = to_records(fin.balance_sheet(period=period))
        ratio   = to_records(fin.ratio(period=period, lang="vi"))

        return {
            "ticker": ticker,
            "period": period,
            "income_statement": income,
            "balance_sheet": balance,
            "ratio": ratio,
        }

    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài")
    except Exception as e:
        raise HTTPException(500, f"Lỗi tài chính: {str(e)}")


@app.get("/api/company/{ticker}")
def get_company(ticker: str):
    """
    Thông tin tổng quan công ty.
    GET /api/company/VNM
    """
    try:
        from vnstock import Company
        ticker = ticker.upper()
        co = Company(symbol=ticker, source="KBS")
        overview = co.overview()
        if overview is None or (hasattr(overview, "empty") and overview.empty):
            raise HTTPException(404, f"Không tìm thấy thông tin {ticker}")

        if hasattr(overview, "to_dict"):
            data = overview.to_dict(orient="records")
            return {"ticker": ticker, "data": data[0] if data else {}}
        return {"ticker": ticker, "data": overview}

    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài")
    except Exception as e:
        raise HTTPException(500, f"Lỗi company info: {str(e)}")


@app.get("/api/technical/{ticker}")
def get_technical(ticker: str, period: int = Query(90, description="Số phiên tính chỉ báo")):
    """
    Tính toán các chỉ báo kỹ thuật: RSI, MACD, BB, MA.
    GET /api/technical/VNM?period=90
    """
    try:
        import pandas as pd
        from vnstock import Quote
        from datetime import date, timedelta

        ticker = ticker.upper()
        end_date = str(date.today())
        start_date = str(date.today() - timedelta(days=period * 2))  # lấy dư để đủ warmup

        df = Quote(symbol=ticker, source="KBS").history(
            start=start_date, end=end_date, interval="d"
        )
        if df is None or df.empty:
            raise HTTPException(404, f"Không có dữ liệu cho {ticker}")

        df = df.reset_index() if df.index.name == "time" else df
        df = df.tail(period + 50).copy()  # giữ đủ cho warmup
        close = df["close"].astype(float)

        # MA
        df["ma20"]  = close.rolling(20).mean().round(0)
        df["ma50"]  = close.rolling(50).mean().round(0)
        df["ma200"] = close.rolling(200).mean().round(0) if len(df) >= 200 else None

        # RSI (14)
        delta = close.diff()
        gain  = delta.clip(lower=0).rolling(14).mean()
        loss  = (-delta.clip(upper=0)).rolling(14).mean()
        rs    = gain / loss.replace(0, 1e-9)
        df["rsi"] = (100 - 100 / (1 + rs)).round(2)

        # MACD (12, 26, 9)
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        df["macd"]        = (ema12 - ema26).round(2)
        df["macd_signal"] = df["macd"].ewm(span=9, adjust=False).mean().round(2)
        df["macd_hist"]   = (df["macd"] - df["macd_signal"]).round(2)

        # Bollinger Bands (20, 2)
        df["bb_mid"]   = close.rolling(20).mean().round(0)
        df["bb_upper"] = (df["bb_mid"] + 2 * close.rolling(20).std()).round(0)
        df["bb_lower"] = (df["bb_mid"] - 2 * close.rolling(20).std()).round(0)

        df = df.tail(period).copy()
        df["time"] = df["time"].astype(str)
        df = df.where(pd.notnull(df), None)

        latest = df.iloc[-1]
        prev   = df.iloc[-2] if len(df) > 1 else latest

        # Tín hiệu đơn giản
        rsi_val    = safe_float(latest.get("rsi"))
        macd_val   = safe_float(latest.get("macd"))
        macd_sig   = safe_float(latest.get("macd_signal"))
        macd_prev  = safe_float(prev.get("macd"))
        macd_sp    = safe_float(prev.get("macd_signal"))
        price      = safe_float(latest.get("close"))
        ma20       = safe_float(latest.get("ma20"))
        ma50       = safe_float(latest.get("ma50"))

        signals = []
        if rsi_val < 30:   signals.append("RSI quá bán - tín hiệu mua")
        elif rsi_val > 70: signals.append("RSI quá mua - cảnh báo")
        if macd_val > macd_sig and macd_prev <= macd_sp:
            signals.append("MACD cắt lên - bullish")
        elif macd_val < macd_sig and macd_prev >= macd_sp:
            signals.append("MACD cắt xuống - bearish")
        if price > ma20 > ma50:
            signals.append("Giá trên MA20 và MA50 - xu hướng tăng")

        return {
            "ticker": ticker,
            "period": period,
            "latest": {
                "time":         str(latest.get("time")),
                "close":        price,
                "rsi":          rsi_val,
                "macd":         macd_val,
                "macd_signal":  macd_sig,
                "macd_hist":    safe_float(latest.get("macd_hist")),
                "ma20":         safe_float(latest.get("ma20")),
                "ma50":         safe_float(latest.get("ma50")),
                "bb_upper":     safe_float(latest.get("bb_upper")),
                "bb_lower":     safe_float(latest.get("bb_lower")),
            },
            "signals": signals,
            "history": df[["time","close","volume","rsi","macd","macd_signal","macd_hist","ma20","ma50","bb_upper","bb_mid","bb_lower"]].to_dict(orient="records"),
        }

    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(503, "vnstock chưa được cài. Cài thêm: pip install pandas")
    except Exception as e:
        raise HTTPException(500, f"Lỗi tính technical: {str(e)}")


@app.get("/api/analyze/{ticker}")
def analyze_full(ticker: str):
    """
    Tổng hợp tất cả data cho 1 mã — endpoint chính cho AI Agent.
    GET /api/analyze/VNM
    """
    ticker = ticker.upper()
    result = {"ticker": ticker}

    # Company info
    try:
        co_res = get_company(ticker)
        result["company"] = co_res.get("data", {})
    except:
        result["company"] = {}

    # Technical
    try:
        ta_res = get_technical(ticker, period=90)
        result["technical"] = {
            "latest": ta_res.get("latest", {}),
            "signals": ta_res.get("signals", []),
        }
    except:
        result["technical"] = {}

    # Financials (latest quarter)
    try:
        fin_res = get_financials(ticker, period="quarter")
        income  = fin_res.get("income_statement", [])
        balance = fin_res.get("balance_sheet", [])
        ratio   = fin_res.get("ratio", [])
        result["financials"] = {
            "latest_income":  income[0]  if income  else {},
            "latest_balance": balance[0] if balance else {},
            "latest_ratio":   ratio[0]   if ratio   else {},
        }
    except:
        result["financials"] = {}

    return result
