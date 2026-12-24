from datetime import date, datetime, timezone
from unittest.mock import patch
import unittest

from core import goals
from core import prices
from core import web_sources


class PriceTests(unittest.TestCase):
    def fixture(self):
        times = [datetime(2025, 1, i, tzinfo=timezone.utc).timestamp() for i in range(1, 6)]
        return {"chart": {"result": [{"meta": {"currency": "INR", "symbol": "TCS.NS",
                "exchangeTimezoneName": "Asia/Kolkata"}, "timestamp": times,
                "indicators": {"quote": [{"close": [100, 120, None, 90, 110]}]}}]}}

    @patch.dict("os.environ", GEMINI_API_KEY="test")
    @patch("core.prices.httpx.get")
    @patch("core.goals.send_gemini")
    def test_price_goal(self, model, get):
        model.return_value = {"steps": [{"tool": "prices", "argument": "TCS.NS 2025-01-01 2025-01-05", "inputs": []}]}
        spec = goals.plan("analyse the stock price of tcs 2025, and tell me any pattern you see.", "")
        get.assert_not_called()
        get.return_value.json.return_value = self.fixture()
        state, result = goals.execute(spec)
        self.assertEqual(state, "verified")
        self.assertIn("+10.00%", result["notes"][0])
        self.assertIn("-25.00%", result["notes"][3])
        self.assertEqual(model.call_count, 1)

    def test_bad_data(self):
        with self.assertRaises(ValueError):
            prices.observations(self.fixture(), "OTHER", date(2025,1,1), date(2025,1,5))
        with self.assertRaises(ValueError):
            prices.parse("https://example.org 2025-01-01 2025-01-05")
        with self.assertRaises(ValueError):
            prices.observations(self.fixture(), "TCS.NS", date(2025,1,1), date(2025,1,1))

    @patch("core.web_sources.read")
    def test_search_fallback(self, read):
        read.side_effect = [ValueError("HTTP 202"), ("", '<a class="result-link" href="https://example.org/">Example</a>', "text/html"),
                            ("https://example.org/", "Real content here", "text/plain")]
        self.assertEqual(web_sources.collect("", "example")[0]["url"], "https://example.org/")
        self.assertIn("lite.duckduckgo.com", read.call_args_list[1].args[0])

    @patch.dict("os.environ", GEMINI_API_KEY="test")
    @patch("core.goals.send_gemini")
    def test_reject_unrequested_forecast(self, model):
        model.return_value = {"steps": [
            {"tool": "search", "argument": "TCS stock price forecast 2026 analysis", "inputs": []},
            {"tool": "answer", "argument": "Analyze forecasts", "inputs": [1]}]}
        with self.assertRaisesRegex(ValueError, "forecast"):
            goals.plan("analyse the stock price of tcs 2026, and tell me any pattern you see.", "")
