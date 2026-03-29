import requests


def convert_currency(base_currency: str, target_currency: str, amount: float):
    if base_currency.upper() == target_currency.upper():
        return round(amount, 2)

    try:
        url = f"https://api.exchangerate-api.com/v4/latest/{base_currency.upper()}"
        response = requests.get(url, timeout=8)
        data = response.json()
        rates = data.get("rates", {})
        rate = rates.get(target_currency.upper())
        if rate:
            return round(amount * rate, 2)
    except Exception:
        pass

    return round(amount, 2)