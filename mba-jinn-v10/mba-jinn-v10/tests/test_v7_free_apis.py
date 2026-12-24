# MBA JINN tests — v7 free no-key tools (all offline, HTTP mocked).
import unittest
from unittest import mock

from core import free_apis


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        if isinstance(self._json, Exception):
            raise self._json
        return self._json


def _get_side_effect(url, params=None, timeout=None):
    if "geocoding-api" in url:
        return FakeResp(json_data={
            "results": [{"name": "Quetta", "latitude": 30.18,
                         "longitude": 66.99}]})
    if "api.open-meteo" in url:
        return FakeResp(json_data={
            "current": {"temperature_2m": 18.5, "weather_code": 0,
                        "wind_speed_10m": 12.0},
            "daily": {"temperature_2m_max": [24.0],
                      "temperature_2m_min": [9.0]},
        })
    if "frankfurter" in url:
        return FakeResp(json_data={"rates": {"PKR": 27845.50}})
    if "aladhan" in url:
        return FakeResp(json_data={
            "data": {
                "timings": {"Fajr": "05:12 (PKT)", "Sunrise": "06:35 (PKT)",
                            "Dhuhr": "12:30 (PKT)", "Asr": "15:45 (PKT)",
                            "Maghrib": "18:10 (PKT)", "Isha": "19:30 (PKT)"},
                "date": {"hijri": {"day": "05",
                                   "month": {"en": "Rabi al-Awwal"}}},
            }})
    raise AssertionError(f"unexpected URL: {url}")


class TestWeather(unittest.TestCase):
    def test_weather_ok(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect):
            out = free_apis.weather("Quetta")
        self.assertIn("Quetta", out)
        self.assertIn("18.5", out)
        self.assertIn("saaf aasmaan", out)  # weathercode 0
        self.assertIn("24.0", out)

    def test_weather_uses_config_default_city(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect) as g:
            free_apis.weather("", {"location": {"city": "Lahore"}})
        first_url = g.call_args_list[0][0][0]
        self.assertIn("geocoding-api", first_url)
        self.assertEqual(g.call_args_list[0][1]["params"]["name"], "Lahore")

    def test_weather_city_not_found(self):
        fake = FakeResp(json_data={"results": []})
        with mock.patch("core.free_apis.requests.get", return_value=fake):
            with self.assertRaises(RuntimeError) as ctx:
                free_apis.weather("NowhereXYZ")
        self.assertIn("nahi mila", str(ctx.exception))

    def test_weather_network_failure(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=ConnectionError("down")):
            with self.assertRaises(RuntimeError):
                free_apis.weather("Quetta")


class TestCurrency(unittest.TestCase):
    def test_convert_ok(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect):
            out = free_apis.convert_currency(100, "USD")
        self.assertIn("USD", out)
        self.assertIn("PKR", out)
        self.assertIn("27,845.50", out)

    def test_convert_case_insensitive(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect) as g:
            free_apis.convert_currency(50, "eur", "pkr")
        params = g.call_args[1]["params"]
        self.assertEqual(params["from"], "EUR")
        self.assertEqual(params["to"], "PKR")

    def test_convert_bad_amount(self):
        with self.assertRaises(RuntimeError):
            free_apis.convert_currency("abc", "USD")


class TestPrayerTimes(unittest.TestCase):
    def test_prayer_times_ok(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect):
            out = free_apis.prayer_times("Quetta")
        self.assertIn("Quetta", out)
        self.assertIn("Fajr 05:12", out)
        self.assertIn("Zohar 12:30", out)  # Dhuhr -> Zohar label
        self.assertIn("Maghrib 18:10", out)
        self.assertIn("Rabi al-Awwal", out)

    def test_prayer_times_uses_karachi_method(self):
        with mock.patch("core.free_apis.requests.get",
                        side_effect=_get_side_effect) as g:
            free_apis.prayer_times("Quetta")
        self.assertEqual(g.call_args[1]["params"]["method"], 1)


if __name__ == "__main__":
    unittest.main()
