"""
scripts/create_sample_data.py

Run this once after installing requirements to create the sample Excel files:
    pip install -r requirements.txt
    python scripts/create_sample_data.py

Creates:
    data/booking_database.xlsx   — Sheets: Bookings, Agent_Registry
    data/booking_api_responses.xlsx — Sheet: BookingAPI_Responses
"""

import os
import sys

# Allow running from project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd

os.makedirs("data", exist_ok=True)

# ── booking_database.xlsx ─────────────────────────────────────────────────────
bookings = {
    "pnr":            ["ABC123","DEF456","GHI789","JKL654","JKL999","MNO321","PQR555","STU888","STU889","VWX111"],
    "status":         ["TICKETED","ON_HOLD","CANCELLED","CANCELLED","ON_HOLD","ON_HOLD","TICKETED","ON_HOLD","ON_HOLD","TICKETED"],
    "abuse_flag":     ["N","Y","N","Y","Y","Y","Y","Y","Y","N"],
    "abuse_type":     ["","SEAT_BLOCKING","","CANCEL_REBOOK","CANCEL_REBOOK","PHANTOM_BOOKING","NAME_CHANGE","DUPLICATE_PNR","DUPLICATE_PNR",""],
    "agent_id":       ["AGT-US-0001","AGT-UK-0099","AGT-US-0001","AGT-IN-0044","AGT-IN-0044","AGT-SG-0021","AGT-AU-0088","AGT-DE-0055","AGT-DE-0055","AGT-US-0001"],
    "office_id":      ["LAX01","LON01","LAX01","DEL01","DEL01","SIN01","SYD01","FRA01","FRA01","LAX01"],
    "passenger_name": ["SMITH/JOHN","GROUP/BOOKING","BROWN/ANN","WHITE/SARAH","WHITE/SARAH","TAN/ALEX","CHANG/LISA","MUELLER/HANS","MUELLER/HANS","JONES/BOB"],
    "route":          ["LAX-NYC","LHR-JFK","SFO-ORD","DEL-LHR","DEL-LHR","SIN-LHR","SYD-LAX","FRA-JFK","FRA-JFK","DFW-LAX"],
    "travel_date":    ["2024-06-01","2024-06-15","2024-07-01","2024-05-20","2024-05-20","2024-07-15","2024-08-10","2024-09-01","2024-09-01","2024-06-20"],
    "booking_date":   ["2024-05-01","2024-05-01","2024-05-03","2024-04-01","2024-04-02","2024-05-01","2024-05-01","2024-05-01","2024-05-01","2024-05-02"],
    "cabin":          ["Y","J","Y","J","J","Y","J","Y","Y","Y"],
    "passengers":     ["1","8","1","1","1","1","1","1","1","1"],
    "fare_currency":  ["USD","GBP","USD","INR","INR","SGD","AUD","EUR","EUR","USD"],
    "fare_amount":    ["500","11040","350","52000","48000","1800","2200","850","850","320"],
    "ticket_number":  ["0012345678","","","0023456789","","","0034567890","","","0045678901"],
    "ticketed":       ["Y","N","N","Y","N","N","Y","N","N","Y"],
    "cancel_date":    ["","","2024-05-10","2024-04-05","","","","","",""],
    "rebooked_pnr":   ["","","","JKL999","","","","","",""],
    "notes":          [
        "Normal booking",
        "8 seats held LHR-JFK no payment",
        "Cancelled by pax",
        "Cancelled after ticket, rebooked at lower fare",
        "Rebooked at lower fare INR48000",
        "Fare shopping - no payment after 72h",
        "Name change attempted post-ticketing",
        "Duplicate booking same pax/route/date",
        "Duplicate booking same pax/route/date",
        "Normal booking",
    ],
}

agents = {
    "agent_id":          ["AGT-US-0001","AGT-UK-0099","AGT-IN-0044","AGT-SG-0021","AGT-AU-0088","AGT-DE-0055"],
    "office_id":         ["LAX01","LON01","DEL01","SIN01","SYD01","FRA01"],
    "city":              ["Los Angeles","London","Delhi","Singapore","Sydney","Frankfurt"],
    "country":           ["US","UK","IN","SG","AU","DE"],
    "status":            ["ACTIVE","SUSPENDED","FLAGGED","MONITORING","FLAGGED","ACTIVE"],
    "risk_level":        ["LOW","CRITICAL","HIGH","MEDIUM","HIGH","LOW"],
    "abuse_count":       ["0","3","1","1","1","2"],
    "escalation_status": ["NONE","IATA_REPORTED","INTERNAL_REVIEW","MONITORING","INTERNAL_REVIEW","NONE"],
    "agent_name":        ["Alice Johnson","James Carter","Priya Sharma","Wei Tan","Lisa Chang","Hans Mueller"],
}

with pd.ExcelWriter("data/booking_database.xlsx", engine="openpyxl") as writer:
    pd.DataFrame(bookings).to_excel(writer, sheet_name="Bookings", index=False)
    pd.DataFrame(agents).to_excel(writer, sheet_name="Agent_Registry", index=False)

print("✓ data/booking_database.xlsx created (Bookings + Agent_Registry sheets)")

# ── booking_api_responses.xlsx ────────────────────────────────────────────────
api_responses = {
    "booking_ref":        ["ABC123","DEF456","GHI789","JKL654","JKL999","MNO321","PQR555","STU888","STU889","VWX111"],
    "origin":             ["LAX","LHR","SFO","DEL","DEL","SIN","SYD","FRA","FRA","DFW"],
    "destination":        ["NYC","JFK","ORD","LHR","LHR","LHR","LAX","JFK","JFK","LAX"],
    "dep_date":           ["2024-06-01","2024-06-15","2024-07-01","2024-05-20","2024-05-20","2024-07-15","2024-08-10","2024-09-01","2024-09-01","2024-06-20"],
    "ret_date":           ["2024-06-10","","","","","","2024-08-20","","","2024-06-25"],
    "airline":            ["AA","BA","UA","AI","AI","SQ","QF","LH","LH","AA"],
    "flight_out":         ["AA100","BA175","UA231","AI101","AI101","SQ322","QF7","LH400","LH400","AA1234"],
    "flight_ret":         ["AA101","","","","","","QF8","","","AA1235"],
    "cabin":              ["Y","J","Y","J","J","Y","J","Y","Y","Y"],
    "passengers":         ["1","8","1","1","1","1","1","1","1","1"],
    "base_fare":          ["400","9800","280","44000","40000","1500","1900","700","700","260"],
    "taxes":              ["100","1240","70","8000","8000","300","300","150","150","60"],
    "total_fare":         ["500","11040","350","52000","48000","1800","2200","850","850","320"],
    "currency":           ["USD","GBP","USD","INR","INR","SGD","AUD","EUR","EUR","USD"],
    "payment_status":     ["PAID","UNPAID","REFUNDED","REFUNDED","UNPAID","UNPAID","PAID","UNPAID","UNPAID","PAID"],
    "payment_method":     ["CARD","NONE","CARD","CARD","NONE","NONE","CARD","NONE","NONE","CARD"],
    "pax_names":          ["SMITH/JOHN MR","GROUP/BOOKING","BROWN/ANN MS","WHITE/SARAH MS","WHITE/SARAH MS","TAN/ALEX MR","CHANG/LISA MS","MUELLER/HANS MR","MUELLER/HANS MR","JONES/BOB MR"],
    "ffp_numbers":        ["AA123456","","UA789012","","","SQ445566","QF001122","","","AA654321"],
    "special_requests":   ["","SEAT_BLOCK_GROUP","","","","","","","",""],
    "booking_channel":    ["WEB","GDS_API","WEB","GDS_API","GDS_API","GDS_API","MOBILE","GDS_API","GDS_API","WEB"],
    "ip_address":         ["192.168.1.1","10.0.0.55","172.16.0.5","10.1.2.3","10.1.2.3","10.5.6.7","203.0.113.9","198.51.100.1","198.51.100.1","192.0.2.10"],
    "device_fingerprint": ["FP001","FP099","FP003","FP044","FP044","FP021","FP088","FP055","FP055","FP001"],
    "abuse_score":        ["5","91","8","72","72","65","55","45","45","3"],
    "abuse_signals":      [
        "normal_booking",
        "MULTIPLE_SEATS_NO_PAYMENT|AGENT_SUSPENDED|GROUP_HOLD_PATTERN|HIGH_REVENUE_RISK",
        "normal_booking|refunded",
        "CANCEL_REBOOK|TICKETED_PNR_CANCELLED|LOWER_FARE_REBOOK|REVENUE_LEAKAGE",
        "CANCEL_REBOOK|REBOOKED_PNR|LOWER_FARE",
        "PHANTOM_BOOKING|NO_PAYMENT_INTENT|FARE_SHOPPING|72H_NO_TICKET",
        "NAME_CHANGE_POST_TICKET|IDENTITY_TRANSFER_RISK",
        "DUPLICATE_PNR|SAME_PAX_ROUTE_DATE|DOUBLE_BOOKING",
        "DUPLICATE_PNR|SAME_PAX_ROUTE_DATE|DOUBLE_BOOKING",
        "normal_booking",
    ],
}

with pd.ExcelWriter("data/booking_api_responses.xlsx", engine="openpyxl") as writer:
    pd.DataFrame(api_responses).to_excel(writer, sheet_name="BookingAPI_Responses", index=False)

print("✓ data/booking_api_responses.xlsx created (BookingAPI_Responses sheet)")
print("\nAll sample data files created successfully.")
