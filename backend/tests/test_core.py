# -*- coding: utf-8 -*-
"""入通價核心單元測試（完全不需網絡、不需 Futu API）。

執行：
  python -X utf8 -m unittest discover -s backend/tests -v
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 必須在 import config / store 之前設定，令所有寫入都落在暫存目錄，唔會改動真正資料
_TMP = Path(tempfile.mkdtemp(prefix="rt_test_"))
os.environ["RT_DATA_DIR"] = str(_TMP / "data")
os.environ["RT_DOCS_DIR"] = str(_TMP / "docs")
os.environ["RT_DISABLE_NOTIFY"] = "1"
for _k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
    os.environ.pop(_k, None)

import calculator as calc_mod  # noqa: E402
import config as cfg_mod  # noqa: E402
import daily_job  # noqa: E402
import export_static  # noqa: E402
import free_data as fd  # noqa: E402
import notify  # noqa: E402
import refresh as refresh_mod  # noqa: E402
import store  # noqa: E402

HOLIDAYS_2026 = {"2026-12-25", "2026-12-26"}


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


def _write_700_cache() -> None:
    """只寫 HK.00700 的合成日線快取（3 日、股數 90 億），不改 watchlist／snapshots。"""
    raw = fd._finalize_daily(
        fd._rows_to_daily_df(
            [
                ["2026-12-22", "10", "10", "10", "10", "100", {}, "0.1", "1.5"],
                ["2026-12-23", "10", "10", "10", "10", "100", {}, "0.1", "1.5"],
                ["2026-12-24", "10", "10", "10", "10", "100", {}, "0.1", "1.5"],
            ]
        )
    )
    raw["source"] = "tencent_raw"
    store.save_cache(
        "00700",
        fd.build_cache_dataframe(raw, "00700", "騰訊控股", 9_000_000_000, 9_000_000_000, fetched_at="2026-12-24T16:30:00+08:00"),
    )


def _snap_700() -> dict:
    return {
        "code": "HK.00700",
        "name": "騰訊控股",
        "last_price": 359.0,
        "prev_close": 355.0,
        "change_pct": 1.13,
        "quote_time": "2026/12/24 16:08:00",
        "total_shares": 9_000_000_000,
        "h_shares": 9_000_000_000,
        "lot_size": 100,
        "currency": "HKD",
        "fetched_at": "2026-12-24T16:30:00+08:00",
    }


def _snap_prelisted(code: str = "HK.03917", name: str = "昆侖新材") -> dict:
    """新上市前（騰訊報價 [40]='U'）快照：有股數但未有日線。"""
    return {
        "code": code,
        "name": name,
        "last_price": 9.03,
        "prev_close": 9.03,
        "change_pct": 0.0,
        "quote_time": "2026/12/28 09:00:00",
        "total_shares": 40_215_517,
        "h_shares": 40_215_517,
        "lot_size": 1000,
        "currency": "HKD",
        "listing_status": "U",
        "prelisted": True,
        "suspension": True,
        "fetched_at": "2026-12-28T18:00:00+08:00",
    }


def seed_sample_700() -> None:
    """建立一隻合成股票 HK.00700（3 日日線、股數 90 億、快照）用於 build/export 測試。"""
    store.write_watchlist(["00700"])
    store.save_snapshots({"HK.00700": _snap_700()})
    _write_700_cache()


class TestCodeNormalize(unittest.TestCase):
    def test_code_to_5_and_hk(self) -> None:
        self.assertEqual(fd.code_to_5("700"), "00700")
        self.assertEqual(fd.code_to_5("HK.00700"), "00700")
        self.assertEqual(fd.code_to_5("hk.01851"), "01851")
        self.assertEqual(fd.code_to_5("0700.HK"), "00700")
        self.assertEqual(fd.code_to_5(700), "00700")
        self.assertEqual(fd.code_to_hk("21"), "HK.00021")
        self.assertTrue(fd.is_hk_code("01851"))
        self.assertFalse(fd.is_hk_code("INVALID"))

    def test_invalid_codes(self) -> None:
        for bad in ("INVALID", "123456", "", None, "HK.", "700A"):
            with self.assertRaises(ValueError):
                fd.code_to_5(bad)

    def test_split_codes_input(self) -> None:
        self.assertEqual(
            fd.split_codes_input("01851, 700;HK.02546，700、  "),
            ["01851", "700", "HK.02546"],
        )
        self.assertEqual(fd.split_codes_input(None), [])
        self.assertEqual(fd.split_codes_input(["700", "700", "1810"]), ["700", "1810"])

    def test_chunks(self) -> None:
        self.assertEqual(list(fd.chunks([1, 2, 3, 4, 5], 2)), [[1, 2], [3, 4], [5]])


class TestNetworkDays(unittest.TestCase):
    def test_2026_dec_holiday(self) -> None:
        # 2026-12-25（五）為假日；12-26/27 週末 → 由 12-25 起計 R = 28,29,30,31 = 4
        self.assertEqual(calc_mod.networkdays_intl("2026-12-25", "2026-12-31", HOLIDAYS_2026), 4)
        # 舊基準：由 12-23 起計 R = 6
        self.assertEqual(calc_mod.networkdays_intl("2026-12-23", "2026-12-31", HOLIDAYS_2026), 6)
        # 唔扣假日會多一日
        self.assertEqual(calc_mod.networkdays_intl("2026-12-25", "2026-12-31", set()), 5)

    def test_edges(self) -> None:
        self.assertEqual(calc_mod.networkdays_intl("2026-12-21", "2026-12-25"), 5)
        self.assertEqual(calc_mod.networkdays_intl("2026-12-31", "2026-12-01"), 0)
        self.assertEqual(calc_mod.networkdays_intl("", "2026-12-31"), 0)
        self.assertEqual(calc_mod.networkdays_intl("2026-12-26", "2026-12-27"), 0)

    def test_parse_holidays(self) -> None:
        self.assertEqual(
            calc_mod.parse_holidays("2026-12-26;2026-12-25, 2026-12-25 bad"),
            {"2026-12-25", "2026-12-26"},
        )
        self.assertEqual(
            calc_mod.holidays_to_string("2026-12-26;2026-12-25;2026-12-25"),
            "2026-12-25;2026-12-26",
        )
        self.assertEqual(calc_mod.parse_holidays(None), set())


class TestCalcStock(unittest.TestCase):
    def _rows(self) -> list[dict]:
        return [
            {"date": "2026-12-21", "open": 9.5, "close": 10.0, "high": 10.2, "low": 9.4, "volume": 100000, "amount": 1000, "issued_shares": 200_000_000, "outstanding_shares": 100_000_000},
            {"date": "2026-12-22", "open": 10.0, "close": 11.0, "high": 11.5, "low": 9.9, "volume": 200000, "amount": 1000, "issued_shares": 200_000_000, "outstanding_shares": 100_000_000},
            {"date": "2026-12-23", "open": 11.0, "close": 12.0, "high": 12.5, "low": 10.8, "volume": 300000, "amount": 1000, "issued_shares": 200_000_000, "outstanding_shares": 100_000_000},
        ]

    def test_formula(self) -> None:
        r = calc_mod.calc_stock(
            self._rows(), "2026-12-31", 10.0, "2026-12-21", HOLIDAYS_2026
        )
        self.assertEqual(r["dataError"], "")
        self.assertEqual(r["N"], 3)
        self.assertEqual(r["lastDate"], "2026-12-23")
        self.assertEqual(r["nextDate"], "2026-12-24")
        self.assertEqual(r["R"], 5)  # 12-24, 28, 29, 30, 31
        self.assertAlmostEqual(r["avgClose"], 11.0)
        self.assertAlmostEqual(r["avgCircMcapYi"], 11.0)  # 11 元 × 1 億股 = 11 億
        self.assertAlmostEqual(r["circMcapYi"], 12.0)
        self.assertAlmostEqual(r["avgTurnover"], 1000.0)
        self.assertAlmostEqual(r["avgMcapYi"], 22.0)  # 11 元 × 2 億總股數
        self.assertEqual(r["issuedShares"], 200_000_000)
        self.assertEqual(r["outstandingShares"], 100_000_000)
        self.assertAlmostEqual(r["requiredFutCirc"], (10 * 8 - 11 * 3) / 5)  # 9.4
        self.assertAlmostEqual(r["requiredPrice"], 9.4)
        self.assertAlmostEqual(r["premiumPct"], (9.4 / 12 - 1) * 100)
        self.assertEqual(calc_mod.classify(r["premiumPct"]), "reached")
        self.assertEqual(calc_mod.status_label("reached"), "🟢 已達標")

    def test_start_filter(self) -> None:
        r = calc_mod.calc_stock(self._rows(), "2026-12-31", 10.0, "2026-12-22", HOLIDAYS_2026)
        self.assertEqual(r["N"], 2)
        self.assertAlmostEqual(r["avgClose"], 11.5)
        # 最後交易日與股數永遠用全段最後一行
        self.assertEqual(r["lastDate"], "2026-12-23")
        self.assertAlmostEqual(r["latestClose"], 12.0)

    def test_errors(self) -> None:
        self.assertEqual(calc_mod.calc_stock([], "2026-12-31", 10.0)["dataError"], "沒有日線資料")
        r = calc_mod.calc_stock(self._rows(), "2026-12-31", 0, "2026-12-21")
        self.assertEqual(r["dataError"], "目標市值必須大於 0")
        r2 = calc_mod.calc_stock(self._rows(), "2026-12-31", 10.0, "2027-01-01")
        self.assertEqual(r2["N"], 0)
        self.assertIn("沒有交易數據", r2["dataError"])

    def test_missing_shares_fallback(self) -> None:
        rows = [
            {"date": "2026-12-22", "open": 10, "close": 10, "high": 10, "low": 10, "issued_shares": 0, "outstanding_shares": 0},
            {"date": "2026-12-23", "open": 10, "close": 10, "high": 10, "low": 10, "issued_shares": 0, "outstanding_shares": 0},
        ]
        r = calc_mod.calc_stock(rows, "2026-12-31", 10.0, "2026-12-21", HOLIDAYS_2026, current_shares=500_000_000)
        self.assertEqual(r["dataError"], "")
        self.assertEqual(r["outstandingShares"], 500_000_000)
        self.assertEqual(r["issuedShares"], 500_000_000)
        self.assertAlmostEqual(r["avgCircMcapYi"], 50.0)

    def test_classify(self) -> None:
        self.assertEqual(calc_mod.classify(-1.0), "reached")
        self.assertEqual(calc_mod.classify(0.0), "reached")
        self.assertEqual(calc_mod.classify(0.01), "near")
        self.assertEqual(calc_mod.classify(50.0), "near")
        self.assertEqual(calc_mod.classify(50.01), "far")
        self.assertEqual(calc_mod.classify(-5, "錯誤"), "error")


class TestLegacyFutuCsvBaseline(unittest.TestCase):
    """舊版 Futu QFQ CSV 兼容 + 基準結果（start 2026-07-01、target 2026-12-31、circ 93、R=6）。"""

    @classmethod
    def setUpClass(cls) -> None:
        fixture = FIXTURES / "HK_01851_20261222_365.csv"
        if not fixture.exists():
            raise unittest.SkipTest("缺少 fixture HK_01851_20261222_365.csv")
        cls.cfg = store.save_config(
            {
                "start_date": "2026-07-01",
                "target_date": "2026-12-31",
                "target_circ": 93.0,
                "holidays": "2026-12-25;2026-12-26",
                "default_days": 365,
            }
        )
        store.add_to_watchlist(["01851"])
        shutil.copyfile(fixture, store.cache_path("HK.01851"))

    def test_legacy_cache_normalized(self) -> None:
        df = store.load_cache("HK.01851")
        self.assertIsNotNone(df)
        self.assertEqual(list(df.columns), list(fd.CACHE_COLS))
        self.assertEqual(len(df), 247)
        self.assertEqual(df["source"].iloc[-1], "futu_legacy")
        self.assertEqual(str(df["date"].iloc[-1]), "2026-12-22")
        self.assertEqual(int(df["outstanding_shares"].iloc[-1]), 500_000_000)
        self.assertEqual(df["name"].iloc[-1], "银杏教育")

    def test_baseline_result(self) -> None:
        meta = store.stock_meta("HK.01851", {}, expected_last_date="2026-12-22")
        self.assertEqual(meta["displayCode"], "01851")
        self.assertEqual(meta["name"], "银杏教育")
        res = store.compute_result(meta, self.cfg, store.load_cache("HK.01851"))
        self.assertEqual(res["dataError"], "")
        self.assertEqual(res["N"], 122)
        self.assertEqual(res["lastDate"], "2026-12-22")
        self.assertEqual(res["R"], 6)
        self.assertAlmostEqual(res["latestClose"], 8.78)
        self.assertAlmostEqual(res["avgCircMcapYi"], 38.697, places=2)
        self.assertAlmostEqual(res["requiredPrice"], 239.431, places=2)
        self.assertAlmostEqual(res["premiumPct"], 2627.0, places=1)
        self.assertEqual(res["status"], "far")
        self.assertEqual(res["source"], "futu_legacy")
        self.assertFalse(res["stale"])

    def test_stale_detection(self) -> None:
        meta = store.stock_meta("HK.01851", {}, expected_last_date="2026-12-24")
        self.assertTrue(meta["stats"]["stale"])


class TestCacheBuilder(unittest.TestCase):
    def test_build_cache_dataframe(self) -> None:
        raw = fd._finalize_daily(
            fd._rows_to_daily_df(
                [
                    ["2026-12-22", "10.0", "10.0", "10.2", "9.8", "1000"],
                    ["2026-12-23", "10.0", "11.0", "11.5", "9.9", "2000", {}, "1.0", "2.5"],
                    ["2026-12-24", "11.0", "12.1", "12.2", "10.5", "3000", {}, "0.5", "3.3"],
                ]
            )
        )
        raw["source"] = "tencent_raw"
        self.assertEqual(len(raw), 3)
        self.assertAlmostEqual(raw["amount"].iloc[0], 1000 * (10 + 10 + 10.2 + 9.8) / 4)
        self.assertAlmostEqual(raw["amount"].iloc[1], 25000.0)  # 2.5 萬港元

        cache = fd.build_cache_dataframe(raw, "01851", "银兴教育", 600_000_000, 500_000_000, fetched_at="2026-12-26T15:00:00+08:00")
        self.assertEqual(list(cache.columns), list(fd.CACHE_COLS))
        self.assertEqual(len(cache), 3)
        self.assertEqual(cache["source"].iloc[0], "tencent_raw")
        self.assertEqual(cache["fetched_at"].iloc[0], "2026-12-26T15:00:00+08:00")
        self.assertEqual(cache["code"].iloc[0], "HK.01851")
        self.assertEqual(cache["time_key"].iloc[0], "2026-12-22 00:00:00")
        self.assertEqual(int(cache["issued_shares"].iloc[-1]), 600_000_000)
        self.assertEqual(int(cache["outstanding_shares"].iloc[-1]), 500_000_000)
        self.assertAlmostEqual(float(cache["market_val"].iloc[-1]), 12.1 * 600_000_000)
        self.assertAlmostEqual(float(cache["circular_market_val"].iloc[-1]), 12.1 * 500_000_000)
        self.assertAlmostEqual(float(cache["change_rate"].iloc[1]), 10.0)
        self.assertAlmostEqual(float(cache["change_rate"].iloc[2]), 10.0)

    def test_build_cache_swaps_missing_shares(self) -> None:
        raw = fd._finalize_daily(fd._rows_to_daily_df([["2026-12-24", "1", "1", "1", "1", "10"]]))
        cache = fd.build_cache_dataframe(raw, "700", "騰訊", 0, 1000)
        self.assertEqual(int(cache["issued_shares"].iloc[0]), 1000)
        self.assertEqual(int(cache["outstanding_shares"].iloc[0]), 1000)

    def test_compact_rows(self) -> None:
        raw = fd._finalize_daily(
            fd._rows_to_daily_df([["2026-12-24", "11.0", "12.1", "12.2", "10.5", "3000", {}, "0.5", "3.3"]])
        )
        raw["source"] = "tencent_raw"
        cache = fd.build_cache_dataframe(raw, "01851", "測試", 600_000_000, 500_000_000)
        rows = fd.compact_rows(cache)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]), len(fd.KLINE_FIELDS))
        self.assertEqual(rows[0][0], "2026-12-24")
        self.assertAlmostEqual(rows[0][2], 12.1)
        self.assertEqual(rows[0][8], 600_000_000)
        self.assertEqual(rows[0][9], 500_000_000)

    def test_sanitize_ohlc(self) -> None:
        import pandas as pd

        df = pd.DataFrame(
            [{"date": "2026-12-24", "open": 10.0, "close": 11.0, "high": 10.5, "low": 9.0, "volume": 100.0, "amount": float("nan")}]
        )
        out = fd._sanitize_ohlc(df)
        self.assertAlmostEqual(float(out["high"].iloc[0]), 11.0)
        self.assertAlmostEqual(float(out["low"].iloc[0]), 9.0)

    def test_finalize_estimates_amount_and_filters_bad_rows(self) -> None:
        import pandas as pd

        df = pd.DataFrame(
            [
                {"date": "2026-12-23", "open": 10.0, "close": 11.0, "high": 11.0, "low": 9.5, "volume": 100.0, "amount": float("nan")},
                {"date": "2026-12-24", "open": 0.0, "close": 11.0, "high": 11.0, "low": 9.5, "volume": 100.0, "amount": 500.0},
            ]
        )
        df["date"] = pd.to_datetime(df["date"])
        out = fd._finalize_daily(df)
        self.assertEqual(len(out), 1)
        self.assertEqual(out["date"].iloc[0], "2026-12-23")
        self.assertAlmostEqual(out["amount"].iloc[0], 100 * (10 + 11 + 11 + 9.5) / 4)


class TestRefreshHelpers(unittest.TestCase):
    def test_filter_completed_bars(self) -> None:
        import pandas as pd

        df = pd.DataFrame({"date": ["2026-12-23", "2026-12-24", "2026-12-25"], "close": [1.0, 2.0, 3.0]})
        out = refresh_mod.filter_completed_bars(df, "2026-12-24")
        self.assertEqual(out["date"].tolist(), ["2026-12-23", "2026-12-24"])
        # 接受 time_key 欄
        df2 = pd.DataFrame({"time_key": ["2026-12-24 00:00:00", "2026-12-25 00:00:00"], "close": [1.0, 2.0]})
        out2 = refresh_mod.filter_completed_bars(df2, "2026-12-24")
        self.assertEqual(len(out2), 1)
        self.assertTrue(refresh_mod.filter_completed_bars(None, "2026-12-24") is None)

    def test_compute_fetch_start(self) -> None:
        today = date(2026, 12, 26)
        # 預設 2 年（config 起始日 2026-07-01 唔夠舊）
        self.assertEqual(refresh_mod.compute_fetch_start({"start_date": "2026-07-01"}, today), today - timedelta(days=cfg_mod.HISTORY_CALENDAR_DAYS))
        # config 起始日較早 → 提前 60 日
        self.assertEqual(refresh_mod.compute_fetch_start({"start_date": "2025-01-01"}, today), date(2024, 11, 2))
        # 指定 days 更早
        self.assertEqual(refresh_mod.compute_fetch_start({"start_date": "2026-07-01"}, today, days=1000), today - timedelta(days=1000))
        # 上限 1090 日
        self.assertEqual(refresh_mod.compute_fetch_start({"start_date": "2020-01-01"}, today, days=5000), today - timedelta(days=cfg_mod.HISTORY_MAX_CALENDAR_DAYS))

    def test_fallback_trade_date(self) -> None:
        # 週五 16:10 後 → 當日；16:09 → 週四
        self.assertEqual(fd._fallback_trade_date(datetime(2026, 12, 18, 16, 10)), "2026-12-18")
        self.assertEqual(fd._fallback_trade_date(datetime(2026, 12, 18, 16, 9)), "2026-12-17")
        # 週六 → 週五
        self.assertEqual(fd._fallback_trade_date(datetime(2026, 12, 19, 12, 0)), "2026-12-18")
        # 週一 10:00 → 上週五
        self.assertEqual(fd._fallback_trade_date(datetime(2026, 12, 21, 10, 0)), "2026-12-18")


class TestConfigWatchlist(unittest.TestCase):
    def test_config_roundtrip_and_validation(self) -> None:
        cfg = store.save_config({"start_date": "2026-07-01", "target_date": "2026-12-31", "target_circ": 93, "default_days": 365})
        self.assertEqual(cfg["start_date"], "2026-07-01")
        self.assertEqual(cfg["target_date"], "2026-12-31")
        self.assertAlmostEqual(cfg["target_circ"], 93.0)
        self.assertEqual(cfg["default_days"], 365)

        cfg2 = store.save_config({"target_circ": "120.5"})
        self.assertAlmostEqual(cfg2["target_circ"], 120.5)
        self.assertEqual(cfg2["start_date"], "2026-07-01")
        store.save_config({"target_circ": 93})

        with self.assertRaises(ValueError):
            store.save_config({"start_date": "2026/07/01"})
        with self.assertRaises(ValueError):
            store.save_config({"target_date": "2026-13-40"})
        with self.assertRaises(ValueError):
            store.save_config({"target_circ": 0})
        with self.assertRaises(ValueError):
            store.save_config({"start_date": "2027-01-01", "target_date": "2026-12-31"})
        with self.assertRaises(ValueError):
            store.save_config({"holidays": "2026-12-25;bad"})

    def test_watchlist(self) -> None:
        store.write_watchlist([])
        added, existing, invalid = store.add_to_watchlist(["01851", "700", "INVALID"])
        self.assertEqual(added, ["HK.01851", "HK.00700"])
        self.assertEqual(existing, [])
        self.assertEqual(invalid, ["INVALID"])
        self.assertEqual(store.read_watchlist(), ["HK.01851", "HK.00700"])
        added2, existing2, _ = store.add_to_watchlist(["hk.700", "1810"])
        self.assertEqual(added2, ["HK.01810"])
        self.assertEqual(existing2, ["HK.00700"])
        self.assertTrue(store.remove_from_watchlist("HK.01851"))
        self.assertFalse(store.remove_from_watchlist("HK.01851"))
        self.assertEqual(store.read_watchlist(), ["HK.00700", "HK.01810"])


class TestSnapshotsAndBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        store.save_config({"start_date": "2026-07-01", "target_date": "2026-12-31", "target_circ": 93.0, "holidays": "2026-12-25;2026-12-26"})
        seed_sample_700()

    def test_stock_meta(self) -> None:
        meta = store.stock_meta("HK.00700", store.load_snapshots(), expected_last_date="2026-12-24")
        self.assertEqual(meta["name"], "騰訊控股")
        self.assertEqual(meta["displayCode"], "00700")
        self.assertEqual(meta["stats"]["rows"], 3)
        self.assertEqual(meta["stats"]["lastDate"], "2026-12-24")
        self.assertEqual(meta["stats"]["source"], "tencent_raw")
        self.assertFalse(meta["stats"]["stale"])
        self.assertEqual(meta["live"]["lotSize"], 100)
        self.assertEqual(meta["live"]["lastPrice"], 359.0)

    def test_build_results(self) -> None:
        cfg = store.load_config()
        br = store.build_results(cfg, expected_last_date="2026-12-24", codes=["HK.00700"])
        self.assertEqual(len(br["results"]), 1)
        r = br["results"][0]
        self.assertEqual(r["code"], "HK.00700")
        self.assertEqual(r["N"], 3)
        self.assertEqual(r["R"], 4)  # 2026-12-24 → 12-31：扣 12-25 假日及 12-26/27 週末，剩 28–31 共 4 日
        # 市值已遠高於 93 億 → 所需股價為負、溢價為負 → 已達標
        self.assertLess(r["requiredPrice"], 0)
        self.assertEqual(r["status"], "reached")
        self.assertEqual(br["summary"]["total"], 1)
        self.assertEqual(br["summary"]["reached"], 1)
        self.assertEqual(br["summary"]["latestLastDate"], "2026-12-24")

    def test_missing_cache_is_error(self) -> None:
        meta = store.stock_meta("HK.00001", {}, expected_last_date="2026-12-24")
        res = store.compute_result(meta, store.load_config(), None)
        self.assertEqual(res["status"], "error")
        self.assertIn("未快取", res["dataError"])

    def test_cache_stats(self) -> None:
        stats = store.cache_stats()
        self.assertGreaterEqual(stats["watchlist"], 1)
        self.assertGreaterEqual(stats["cached"], 1)
        self.assertEqual(stats["latest_date"], "2026-12-24")
        self.assertIn("tencent_raw", stats["by_source"])


class TestPendingListingAndFreshness(unittest.TestCase):
    """新上市前（未有日線）股票唔當數據異常；以及 GitHub Actions 多重排程 --skip-if-fresh 判斷。"""

    def setUp(self) -> None:
        store.save_config(
            {
                "start_date": "2026-07-01",
                "target_date": "2026-12-31",
                "target_circ": 93.0,
                "holidays": "2026-12-25;2026-12-26;2027-01-01",
            }
        )
        store.write_watchlist(["00700", "03917"])
        store.save_snapshots({"HK.00700": _snap_700(), "HK.03917": _snap_prelisted()})
        _write_700_cache()
        store.delete_cache("03917")

    def test_pending_meta_and_result(self) -> None:
        snaps = store.load_snapshots()
        meta = store.stock_meta("HK.03917", snaps, expected_last_date="2026-12-28")
        self.assertTrue(meta["pendingListing"])
        self.assertTrue(meta["stats"]["pendingListing"])
        self.assertEqual(meta["stats"]["error"], "")
        self.assertFalse(meta["stats"]["stale"])
        self.assertEqual(meta["name"], "昆侖新材")
        self.assertTrue(meta["live"]["prelisted"])
        self.assertEqual(meta["live"]["listingStatus"], "U")
        res = store.compute_result(meta, store.load_config(), None)
        self.assertEqual(res["status"], "pending")
        self.assertEqual(res["statusLabel"], "⏳ 新上市")
        self.assertTrue(res["pendingListing"])
        self.assertIn("新上市", res["dataError"])

    def test_pending_summary_and_sort(self) -> None:
        br = store.build_results(store.load_config(), expected_last_date="2026-12-28")
        self.assertEqual(br["summary"]["total"], 2)
        self.assertEqual(br["summary"]["pending"], 1)
        self.assertEqual(br["summary"]["error"], 0)
        self.assertEqual(br["summary"]["reached"], 1)
        self.assertEqual([r["code"] for r in br["results"]], ["HK.00700", "HK.03917"])
        self.assertEqual(br["results"][1]["status"], "pending")

    def test_pending_refresh_not_failure(self) -> None:
        quotes = {
            "HK.03917": {
                "code": "HK.03917",
                "name": "昆侖新材",
                "total_shares": 40_215_517,
                "h_shares": 40_215_517,
                "prelisted": True,
                "listing_status": "U",
            }
        }
        with (
            mock.patch.object(refresh_mod.fd, "fetch_tencent_quotes", return_value=(quotes, [])),
            mock.patch.object(refresh_mod.fd, "latest_completed_trade_date", return_value="2026-12-28"),
            mock.patch.object(
                refresh_mod.fd, "fetch_daily_raw", side_effect=AssertionError("新上市前唔應該抓日線")
            ),
        ):
            res = refresh_mod.refresh_codes(
                ["HK.03917"], cfg=store.load_config(), options=refresh_mod.RefreshOptions(workers=1)
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["success"], 0)
        self.assertEqual(res["pending"], 1)
        self.assertEqual(res["failed"], 0)
        r = res["results"][0]
        self.assertTrue(r["pending"])
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "")
        self.assertIn("新上市", r["note"])

    def test_is_already_fresh(self) -> None:
        meta_path = Path(cfg_mod.DOCS_DIR) / "data" / "meta.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text("{}", encoding="utf-8")
        today = store.now_hkt_str()[:10]
        state = {
            "last_run_date": today,
            "last_completed_trade_date": "2026-12-28",
            "last_watchlist": ["HK.00700", "HK.03917"],
            "last_refresh": {"total": 2, "success": 1, "pending": 1, "failed": 0},
            "last_export": {"at": "2026-12-28T18:00:00+08:00"},
            "notify": {},
        }
        watch = ["HK.00700", "HK.03917"]
        self.assertTrue(daily_job.is_already_fresh(state, watch, "2026-12-28"))
        # 排程次序不同唔影響
        self.assertTrue(daily_job.is_already_fresh(state, ["HK.03917", "HK.00700"], "2026-12-28"))
        # 有新的完成交易日 → 要跑
        self.assertFalse(daily_job.is_already_fresh(state, watch, "2026-12-29"))
        # 今日已跑完但 watchlist 改咗 → 要跑
        self.assertFalse(daily_job.is_already_fresh(state, watch + ["HK.01810"], "2026-12-28"))
        # 上次有失敗 → 要跑
        s2 = dict(state, last_refresh={"total": 2, "success": 1, "failed": 1})
        self.assertFalse(daily_job.is_already_fresh(s2, watch, "2026-12-28"))
        # 不是今日跑過 → 要跑
        self.assertFalse(daily_job.is_already_fresh(dict(state, last_run_date="2026-12-26"), watch, "2026-12-28"))
        # 舊 state 冇 last_watchlist → 要跑
        s3 = dict(state)
        s3.pop("last_watchlist")
        self.assertFalse(daily_job.is_already_fresh(s3, watch, "2026-12-28"))
        # docs meta 唔存在 → 要跑
        meta_path.unlink()
        self.assertFalse(daily_job.is_already_fresh(state, watch, "2026-12-28"))

    def test_pending_notify_message(self) -> None:
        site = {
            "generated_at_hkt": "2026-12-28 18:00 HKT",
            "expected_last_date": "2026-12-28",
            "config": {"target_date": "2026-12-31", "target_circ": 93, "holidays": "2026-12-25;2026-12-26;2027-01-01"},
            "summary": {"total": 1, "reached": 0, "near": 0, "far": 0, "pending": 1, "error": 0, "stale": 0},
            "results": [
                {
                    "code": "HK.03917",
                    "displayCode": "03917",
                    "name": "昆侖新材",
                    "status": "pending",
                    "dataError": "新上市／未開始交易（未有日線）",
                    "lastDate": "",
                    "premiumPct": 0,
                }
            ],
        }
        msg = notify.format_daily_message(site, "")
        self.assertIn("⏳ 新上市 1", msg)
        self.assertIn("⏳ 03917 昆侖新材：新上市", msg)


class TestExportStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        store.save_config({"start_date": "2026-07-01", "target_date": "2026-12-31", "target_circ": 93.0, "holidays": "2026-12-25;2026-12-26"})
        seed_sample_700()

    def test_build_and_write(self) -> None:
        site = export_static.build_site_data(expected_last_date="2026-12-24")
        self.assertTrue(site["static"])
        self.assertEqual(site["expected_last_date"], "2026-12-24")
        self.assertEqual([s["code"] for s in site["stocks"]], ["HK.00700"])
        self.assertEqual(len(site["stocks"][0]["rows"]), 3)
        self.assertEqual(len(site["stocks"][0]["rows"][0]), len(fd.KLINE_FIELDS))
        self.assertEqual(site["stocks"][0]["filename"], "HK_00700.csv")
        monthly = site["results"][0]["monthlyTurnover"]
        self.assertEqual(monthly["latest"]["month"], "2026-12")
        self.assertIn("monthlyQualified", site["summary"])
        self.assertIn("monthlyNotQualified", site["summary"])

        docs = _TMP / "docs_test" / "out"
        info = export_static.write_static(site, docs_dir=docs)
        self.assertEqual(info["stocks"], 1)
        self.assertEqual(info["rows"], 3)

        self.assertTrue((docs / ".nojekyll").exists())
        admin_html = (docs / "admin.html").read_text(encoding="utf-8")
        self.assertIn("rtAdminToken", admin_html)
        self.assertIn("data/watchlist.csv", admin_html)
        self.assertIn("actions/workflows/", admin_html)
        html = (docs / "index.html").read_text(encoding="utf-8")
        self.assertIn("window.__RT_STATIC__ = true", html)
        self.assertIn('src="data/site.js"', html)
        self.assertNotIn(export_static.STATIC_INJECT_MARKER, html)
        self.assertIn("<style>", html)
        self.assertIn("function calcStock", html)
        self.assertIn("function renderChart", html)
        self.assertNotIn('<script src="core.js"></script>', html)

        site_js = (docs / "data" / "site.js").read_text(encoding="utf-8")
        self.assertTrue(site_js.startswith("window.__RT_STATIC__ = true;"))
        self.assertIn("window.__RT_STATIC_DATA__ = ", site_js)

        meta = json.loads((docs / "data" / "meta.json").read_text(encoding="utf-8"))
        self.assertNotIn("stocks", meta)
        self.assertEqual(len(meta["stock_files"]), 1)
        self.assertEqual(meta["stock_files"][0]["url"], "data/kline/HK_00700.json")
        self.assertEqual(meta["config"]["start_date"], "2026-07-01")

        kline = json.loads((docs / "data" / "kline" / "HK_00700.json").read_text(encoding="utf-8"))
        self.assertEqual(kline["code"], "HK.00700")
        self.assertEqual(len(kline["rows"]), 3)
        self.assertEqual(kline["rows"][0][0], "2026-12-22")

    def test_render_index_html_fallback_without_marker(self) -> None:
        fdir = _TMP / "fe"
        fdir.mkdir(parents=True, exist_ok=True)
        (fdir / "style.css").write_text("body{color:red}", encoding="utf-8")
        (fdir / "core.js").write_text("var a = '</script>';", encoding="utf-8")
        html = (
            '<html><head><link rel="stylesheet" href="style.css" /></head>'
            '<body><script src="core.js"></script><h1>Hi</h1></body></html>'
        )
        out = export_static.render_index_html(html, frontend_dir=fdir)
        self.assertIn("<style>", out)
        self.assertIn("body{color:red}", out)
        self.assertIn("window.__RT_STATIC__ = true", out)
        self.assertIn("<\\/script>", out)
        self.assertNotIn("</script>';", out)
        self.assertIn("<h1>Hi</h1>", out)
        # 完全冇 marker、冇 link/script 的 HTML 都唔會出錯
        plain = export_static.render_index_html("<html><body><h1>Hi</h1></body></html>", frontend_dir=fdir)
        self.assertIn("window.__RT_STATIC__ = true", plain)
        self.assertIn("<h1>Hi</h1>", plain)


class TestMonthlyTurnover(unittest.TestCase):
    @staticmethod
    def _rows():
        # 流通股數 100000：volume 50 -> 0.05%；volume 0 -> 0%；volume 100 -> 0.1%
        return [
            {"date": "2026-11-02", "close": 1.0, "volume": 50, "outstanding_shares": 100000},
            {"date": "2026-11-03", "close": 1.0, "volume": 0, "outstanding_shares": 100000},
            {"date": "2026-11-04", "close": 1.0, "volume": 100, "outstanding_shares": 100000},
            {"date": "2026-12-01", "close": 1.0, "volume": 60, "outstanding_shares": 100000},
            {"date": "2026-12-30", "close": 1.0, "volume": 60, "outstanding_shares": 100000},
            # 最後完成交易日之後的 row 唔應計入
            {"date": "2026-12-31", "close": 1.0, "volume": 100000, "outstanding_shares": 100000},
        ]

    def test_arithmetic_mean_and_strict_threshold(self) -> None:
        res = calc_mod.calc_monthly_turnover(self._rows(), expected_last_date="2026-12-30", today_hkt="2026-12-31")
        self.assertEqual(res["thresholdPct"], 0.05)
        months = {m["month"]: m for m in res["months"]}
        # Nov: (0.05 + 0 + 0.1) / 3 = 0.05 → 嚴格大於 0.05 才算達標，所以呢個月唔達標
        self.assertAlmostEqual(months["2026-11"]["avgTurnoverPct"], 0.05)
        self.assertEqual(months["2026-11"]["tradingDays"], 3)
        self.assertFalse(months["2026-11"]["qualified"])
        # Dec: 只計到 2026-12-30 → (0.06 + 0.06) / 2 = 0.06
        self.assertAlmostEqual(months["2026-12"]["avgTurnoverPct"], 0.06)
        self.assertEqual(months["2026-12"]["tradingDays"], 2)
        self.assertTrue(months["2026-12"]["qualified"])
        self.assertTrue(months["2026-12"]["incomplete"])
        self.assertEqual(res["latest"]["month"], "2026-12")
        self.assertEqual(res["latest"]["asOfDate"], "2026-12-30")
        self.assertEqual([m["month"] for m in res["months"]], ["2026-12", "2026-11"])

    def test_empty_month_skipped_and_no_rows(self) -> None:
        rows = [
            {"date": "2026-10-02", "close": 1.0, "volume": 50, "outstanding_shares": 100000},
            {"date": "2026-12-01", "close": 1.0, "volume": 50, "outstanding_shares": 100000},
        ]
        res = calc_mod.calc_monthly_turnover(rows, expected_last_date="2026-12-01", today_hkt="2027-01-05")
        self.assertEqual([m["month"] for m in res["months"]], ["2026-12", "2026-10"])
        self.assertFalse(res["months"][0]["incomplete"])
        empty = calc_mod.calc_monthly_turnover([], expected_last_date="2026-12-30")
        self.assertIsNone(empty["latest"])
        self.assertEqual(empty["months"], [])

    def test_missing_outstanding_falls_back_to_latest_shares(self) -> None:
        rows = [
            {"date": "2026-11-02", "close": 1.0, "volume": 50, "outstanding_shares": 0},
            {"date": "2026-11-03", "close": 1.0, "volume": 50, "outstanding_shares": 100000},
        ]
        res = calc_mod.calc_monthly_turnover(rows, expected_last_date="2026-11-03", today_hkt="2026-12-01")
        self.assertAlmostEqual(res["latest"]["avgTurnoverPct"], 0.05)


class TestNotify(unittest.TestCase):
    def _site(self) -> dict:
        return {
            "expected_last_date": "2026-12-24",
            "generated_at_hkt": "2026-12-24 17:30 HKT",
            "config": {"target_date": "2026-12-31", "target_circ": 93.0, "holidays": "2026-12-25"},
            "summary": {"total": 2, "reached": 1, "near": 0, "far": 1, "error": 0, "stale": 0},
            "results": [
                {"code": "HK.00700", "displayCode": "00700", "name": "騰訊控股", "status": "reached", "lastDate": "2026-12-24", "requiredPrice": 100.0, "latestClose": 359.0, "premiumPct": -72.14, "stale": False},
                {"code": "HK.01851", "displayCode": "01851", "name": "银杏教育", "status": "far", "lastDate": "2026-12-24", "requiredPrice": 354.95, "latestClose": 8.315, "premiumPct": 4168.8, "stale": True},
            ],
        }

    def test_format_message(self) -> None:
        msg = notify.format_daily_message(self._site(), "https://example.com/app/")
        self.assertIn("入通價每日更新", msg)
        self.assertIn("2026-12-24（四）", msg)
        self.assertIn("剩餘 R = 4 日", msg)
        self.assertIn("🟢 已達標 1", msg)
        self.assertIn("00700 騰訊控股", msg)
        self.assertIn("溢價 -72.1%", msg)
        self.assertIn("+4168.8%", msg)
        self.assertIn("⏳未更新", msg)
        self.assertIn("https://example.com/app/", msg)
        self.assertNotIn("🔗", notify.format_daily_message(self._site(), ""))

    def test_chunk_message(self) -> None:
        self.assertEqual(notify.chunk_message(""), [])
        self.assertEqual(notify.chunk_message("abc"), ["abc"])
        lines = "\n".join(f"line {i} " + "x" * 50 for i in range(40))
        chunks = notify.chunk_message(lines, limit=300)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 300 for c in chunks))
        self.assertEqual("\n".join(chunks), lines)
        hard = notify.chunk_message("y" * 500, limit=200)
        self.assertTrue(all(len(c) <= 200 for c in hard))
        self.assertEqual("".join(hard), "y" * 500)

    def test_credentials_and_config(self) -> None:
        self.assertFalse(notify.notify_configured())
        os.environ["TELEGRAM_BOT_TOKEN"] = "token123"
        os.environ["TELEGRAM_CHAT_ID"] = "111, 222;333"
        saved_disable = os.environ.pop("RT_DISABLE_NOTIFY", None)
        try:
            self.assertTrue(notify.notify_configured())
            self.assertEqual(notify._telegram_credentials(), ("token123", ["111", "222", "333"]))
            os.environ["RT_DISABLE_NOTIFY"] = "1"
            self.assertFalse(notify.notify_configured())
        finally:
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            os.environ.pop("TELEGRAM_CHAT_ID", None)
            if saved_disable is None:
                os.environ.pop("RT_DISABLE_NOTIFY", None)
            else:
                os.environ["RT_DISABLE_NOTIFY"] = saved_disable

    def test_notify_missing_config(self) -> None:
        res = notify.send_text("hello")
        self.assertFalse(res.ok)
        self.assertTrue(res.error)

    def test_fingerprint(self) -> None:
        a = daily_job.notify_fingerprint(self._site())
        b = daily_job.notify_fingerprint(self._site())
        self.assertEqual(len(a), 16)
        self.assertEqual(a, b)
        other = self._site()
        other["results"][0]["premiumPct"] = -1.0
        self.assertNotEqual(a, daily_job.notify_fingerprint(other))


if __name__ == "__main__":
    unittest.main(verbosity=2)
