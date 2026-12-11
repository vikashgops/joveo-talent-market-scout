from app.analysis.normalize import (annualise, country_for_location, detect_currency,
                                    detect_period, parse_salary_text, posting_annual_range)
from app.models import Posting


def test_lpa_range_applies_the_multiplier_to_both_numbers():
    low, high, period, currency = parse_salary_text("INR 18 - 23 LPA", "in")
    assert (low, high, period, currency) == (1_800_000, 2_300_000, "year", "INR")


def test_hourly_rate_is_detected_and_annualised():
    low, high, period, _ = parse_salary_text("$45 - $55 an hour", "us")
    assert (low, high, period) == (45, 55, "hour")
    assert annualise(45, "hour") == 93_600


def test_thousands_suffix():
    low, high, _, currency = parse_salary_text("£40k - £50k per annum", "gb")
    assert (low, high, currency) == (40_000, 50_000, "GBP")


def test_indian_digit_grouping_is_parsed():
    low, high, period, _ = parse_salary_text("₹8,00,000 - ₹12,00,000 a year", "in")
    assert (low, high, period) == (800_000, 1_200_000, "year")


def test_monthly_is_annualised():
    assert annualise(50_000, "month") == 600_000


def test_prose_without_a_period_is_not_a_salary():
    low, high, period, _ = parse_salary_text("2-4 years of experience required", "in", require_period=True)
    assert (low, high, period) == (None, None, None)


def test_predicted_pay_is_excluded_from_the_range():
    posting = Posting(id="1", title="Analyst", company="Acme", location="Pune",
                      salary_min=900_000, salary_max=1_100_000, salary_period="predicted")
    low, high, _, source = posting_annual_range(posting, "in")
    assert (low, high, source) == (None, None, "predicted")


def test_country_inference():
    assert country_for_location("Bengaluru, Karnataka") == "in"
    assert country_for_location("Austin, Texas") == "us"
    assert country_for_location("London") == "gb"
    assert country_for_location("Somewhere") == "in"


def test_currency_and_period_detection():
    assert detect_currency("paid in euros") == "EUR"
    assert detect_period("per month") == "month"
