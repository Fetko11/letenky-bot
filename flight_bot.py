import datetime
import json
import os
import requests

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")
AIRPORTS = ["VIE", "KSC", "BTS", "BRQ"]

MAX_ROUND_TRIP_EUR = 45.0   # obojsmerné do 20 €
MAX_ONE_WAY_EUR = 13.0      # jednosmerné do 10 €
TRIP_DAYS_MIN = 2           # min. dĺžka výletu pre obojsmerné
TRIP_DAYS_MAX = 6           # max. dĺžka výletu pre obojsmerné
PING_PRICE_EUR = 10.0       # pri cene do 10 € pošle @everyone notifikáciu
SEEN_FILE = "seen.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen))[-1000:], f, indent=2)

def send_discord(embed, ping=False):
    if not WEBHOOK_URL:
        print("Chýba DISCORD_WEBHOOK_URL!")
        return
    payload = {"embeds": [embed]}
    if ping:
        payload["content"] = "@everyone 🚨 **LETENKA DO 10 €!**"
    r = requests.post(WEBHOOK_URL, json=payload, timeout=15)
    if r.status_code not in (200, 204):
        print(f"Discord chyba {r.status_code}: {r.text}")

def booking_url(origin, dest, date_out, date_in=None):
    base = (
        f"https://www.ryanair.com/gb/en/trip/flights/select"
        f"?adults=1&teens=0&children=0&infants=0"
        f"&dateOut={date_out}&originIata={origin}&destinationIata={dest}"
    )
    if date_in:
        return base + f"&dateIn={date_in}&isReturn=true"
    return base + "&isReturn=false"

def check_round_trip(origin, date_from, date_to_rt, date_in_from, date_in_to, seen):
    url = "https://www.ryanair.com/api/farfnd/v4/roundTripFares"
    params = {
        "departureAirportIataCode": origin,
        "outboundDepartureDateFrom": date_from,
        "outboundDepartureDateTo": date_to_rt,
        "inboundDepartureDateFrom": date_in_from,
        "inboundDepartureDateTo": date_in_to,
        "durationFrom": TRIP_DAYS_MIN,
        "durationTo": TRIP_DAYS_MAX,
        "market": "en-ie",
        "adultPaxCount": 1,
        "currency": "EUR",
        "priceValueTo": int(MAX_ROUND_TRIP_EUR),
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if not r.ok:
            print(f"RT chyba pre {origin} ({r.status_code}): {r.text}")
            return 0
        fares = r.json().get("fares", [])
    except Exception as e:
        print(f"RT chyba pre {origin}: {e}")
        return 0

    sent = 0
    for item in fares:
        out = item.get("outbound", {})
        inb = item.get("inbound", {})
        price = item.get("summary", {}).get("price", {}).get("value")
        currency = item.get("summary", {}).get("price", {}).get("currencyCode", "EUR")
        if price is None or price > MAX_ROUND_TRIP_EUR:
            continue

        dest = out.get("arrivalAirport", {}).get("iataCode", "")
        dest_name = out.get("arrivalAirport", {}).get("name", dest)
        date_out = out.get("departureDate", "")[:10]
        date_in = inb.get("departureDate", "")[:10]
        deal_id = f"RT|{origin}|{dest}|{date_out}|{date_in}|{price:.2f}"
        if deal_id in seen:
            continue

        should_ping = price <= PING_PRICE_EUR
        if price <= 2.0:
            tag, color = "🚨🚨 MOŽNÁ CHYBA / CENTOVKA", 0xFF00FF
        elif price <= 5.0:
            tag, color = "🚨 ULTRA LOW-COST", 0xFF0000
        elif should_ping:
            tag, color = "🚨 OBOJSMERNÁ DO 10 €", 0xFF5722
        else:
            tag, color = "🔥 OBOJSMERNÁ", 0x00C853

        embed = {
            "title": f"{tag}: {origin} ⇄ {dest_name} ({dest}) za {price:.2f} {currency}",
            "url": booking_url(origin, dest, date_out, date_in),
            "color": color,
            "fields": [
                {"name": "Odlet", "value": date_out, "inline": True},
                {"name": "Návrat", "value": date_in, "inline": True},
                {"name": "Cena", "value": f"**{price:.2f} {currency}**", "inline": True},
            ],
        }
        send_discord(embed, ping=should_ping)
        seen.add(deal_id)
        sent += 1
    return sent

def check_one_way(origin, date_from, date_to, seen):
    url = "https://www.ryanair.com/api/farfnd/v4/oneWayFares"
    params = {
        "departureAirportIataCode": origin,
        "outboundDepartureDateFrom": date_from,
        "outboundDepartureDateTo": date_to,
        "market": "en-ie",
        "adultPaxCount": 1,
        "currency": "EUR",
        "priceValueTo": int(MAX_ONE_WAY_EUR),
        "limit": 50,
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if not r.ok:
            print(f"OW chyba pre {origin} ({r.status_code}): {r.text}")
            return 0
        fares = r.json().get("fares", [])
    except Exception as e:
        print(f"OW chyba pre {origin}: {e}")
        return 0

    sent = 0
    for item in fares:
        out = item.get("outbound", {})
        price = item.get("summary", {}).get("price", {}).get("value")
        currency = item.get("summary", {}).get("price", {}).get("currencyCode", "EUR")
        if price is None or price > MAX_ONE_WAY_EUR:
            continue

        dest = out.get("arrivalAirport", {}).get("iataCode", "")
        dest_name = out.get("arrivalAirport", {}).get("name", dest)
        date_out = out.get("departureDate", "")[:10]
        deal_id = f"OW|{origin}|{dest}|{date_out}|{price:.2f}"
        if deal_id in seen:
            continue

        should_ping = price <= PING_PRICE_EUR
        if price <= 2.0:
            tag, color = "🚨🚨 CENTOVKA JEDNOSMERNÁ", 0xFF00FF
        elif price <= 5.0:
            tag, color = "🚨 PÁR-EUROVÁ JEDNOSMERNÁ", 0xFF0000
        else:
            tag, color = "✈️ JEDNOSMERNÁ DO 10 €", 0x2979FF

        embed = {
            "title": f"{tag}: {origin} → {dest_name} ({dest}) za {price:.2f} {currency}",
            "url": booking_url(origin, dest, date_out),
            "color": color,
            "fields": [
                {"name": "Odlet", "value": date_out, "inline": True},
                {"name": "Cena", "value": f"**{price:.2f} {currency}**", "inline": True},
            ],
        }
        send_discord(embed, ping=should_ping)
        seen.add(deal_id)
        sent += 1
    return sent

def main():
    today = datetime.date.today()
    date_from = today.isoformat()
    date_to_ow = (today + datetime.timedelta(days=360)).isoformat()
    date_to_rt = (today + datetime.timedelta(days=180)).isoformat()
    date_in_from = (today + datetime.timedelta(days=TRIP_DAYS_MIN)).isoformat()
    date_in_to = (today + datetime.timedelta(days=180 + TRIP_DAYS_MAX)).isoformat()

    seen = load_seen()
    total_sent = 0
    for origin in AIRPORTS:
        total_sent += check_round_trip(origin, date_from, date_to_rt, date_in_from, date_in_to, seen)
        total_sent += check_one_way(origin, date_from, date_to_ow, seen)

    save_seen(seen)
    print(f"Hotovo. Poslaných nových ponúk: {total_sent}")

if __name__ == "__main__":
    main()
