"""Names of the settings. None of them has a value until the user enters one."""
DOMAIN = "arsle"

CAR = "device_id"
BATTERY = "battery_kwh"
HEALTH = "battery_health"
POWER = "charging_power_kw"
LOSS = "charging_loss"
TARGET = "target"
DEPARTURE = "departure"
WEEKEND = "departure_weekend"
PRICE = "price"
CURRENCY = "currency"
WEATHER = "weather"
MARGIN = "margin"
COLD = "cold"
CABLE_TIME = "cable_time"
BEGIN = "begin"  # answers from the setup guide that become switches

# Neutral starting points for fine tuning, not a description of any car or home.
NEUTRAL = {MARGIN: 15, COLD: 0}
