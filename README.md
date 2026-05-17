# Flight Booking Abuse Detection — Multi-Agent System

> An AI-powered, multi-agent pipeline that detects booking abuse in Amadeus GDS 
> flights, creates ServiceNow incidents, and exposes a FastAPI + Azure Functions interface.

---

## 1. Architecture Overview

```
                        ┌──────────────────────────────────────┐
                        │           Entrypoints                │
                        │  POST /process-request  POST /chat   │
                        │  Azure Function HTTP Trigger          │
                        └──────────────────┬───────────────────┘
                                           │
                        ┌──────────────────▼───────────────────┐
                        │        Agent 0 — Orchestrator        │
                        │  5-Step Investigation Protocol       │
                        │  ConversationBufferWindowMemory(k=5) │
                        └──┬─────────────┬──────────┬──────────┘
                           │             │          │
             ┌─────────────▼──┐  ┌───────▼──┐  ┌───▼──────────────┐
             │  Agent 1       │  │ Agent 2  │  │ Agent 3          │
             │  Log Agent     │  │ Excel    │  │ Booking API      │
             │                │  │ Agent    │  │ Agent            │
             │ search_amadeus │  │ search_  │  │ get_booking_     │
             │ _logs          │  │ booking_ │  │ api_details      │
             │                │  │ database │  │ analyse_abuse_   │
             │                │  │ get_     │  │ signals          │
             │                │  │ agent_   │  │                  │
             │                │  │ profile  │  │                  │
             └────────────────┘  └──────────┘  └──────────────────┘
                                           │
                        ┌──────────────────▼───────────────────┐
                        │         ServiceNow                   │
                        │  create_snow_incident                │
                        │  POST /api/now/table/incident        │
                        └──────────────────────────────────────┘
```

**Investigation Protocol (Agent 0):**
1. **Step 1** — `log_analysis_agent` → searches `amadeus_app.log` for abuse evidence
2. **Step 2** — `booking_database_agent` → queries Excel booking DB + agent registry
3. **Step 3** — `booking_api_agent` → retrieves live API data + LLM signal analysis
4. **Step 4** — Synthesise findings → determine priority + assignment group
5. **Step 5** — `create_snow_incident` → POST incident to ServiceNow

---

## 2. Abuse Types Detected

| Abuse Type | Description |
|---|---|
| `SEAT_BLOCKING` | Agent holds multiple seats (group PNRs) with no payment intent |
| `CANCEL_REBOOK` | Agent cancels a ticketed PNR and immediately rebooks at a lower fare |
| `PHANTOM_BOOKING` | Agent creates live bookings purely to fare-shop, never pays |
| `NAME_CHANGE` | Post-ticket name change attempt to transfer a ticket to another person |
| `DUPLICATE_PNR` | Same passenger / route / date booked multiple times by the same agent |

---

## 3. Setup

### Prerequisites
- Python 3.11+
- OpenAI API key
- ServiceNow developer instance (optional for local testing — incidents will fail gracefully)

### Install & Run

```bash
# 1. Clone and navigate to the project
cd multiagentsystem/flight_abuse_detection

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy and populate the environment file
cp .env.example .env
# Edit .env — at minimum fill in OPENAI_API_KEY

# 4. Generate sample data files (booking Excel + API responses)
python scripts/create_sample_data.py

# 5. Start the API server
uvicorn entrypoints.app:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`.  
Interactive docs: `http://localhost:8000/docs`

---

## 4. curl Examples

### Investigate PNR DEF456 (Seat Blocking — Critical)

```bash
curl -X POST http://localhost:8000/process-request \
  -H "Content-Type: application/json" \
  -d '{
    "record_id": "DEF456",
    "description": "Suspected seat blocking on LHR-JFK route — 8 seats held, no payment.",
    "source": "ms_forms"
  }'
```

Expected response:
```json
{
  "conversation_id": "...",
  "incident_number": "INC0001234",
  "priority": "1-Critical",
  "assignment_group": "Fraud & Revenue Integrity",
  "agent_outputs": { ... },
  "full_summary": "...",
  "duration_ms": 4231
}
```

### Investigate Normal PNR ABC123

```bash
curl -X POST http://localhost:8000/process-request \
  -H "Content-Type: application/json" \
  -d '{
    "record_id": "ABC123",
    "description": "Routine check on booking ABC123.",
    "source": "chat"
  }'
```

### Follow-up Chat

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What was the revenue at risk for the DEF456 case?",
    "conversation_id": "YOUR-CONVERSATION-ID"
  }'
```

### Health Check

```bash
curl http://localhost:8000/health
```

---

## 5. Running Tests

```bash
# From the flight_abuse_detection directory
pip install pytest pytest-asyncio

# Run all tests
pytest tests/ -v

# Run a specific test file
pytest tests/test_log_agent.py -v
pytest tests/test_excel_agent.py -v
pytest tests/test_booking_agent.py -v
pytest tests/test_orchestrator.py -v

# With coverage
pip install pytest-cov
pytest tests/ --cov=. --cov-report=term-missing
```

**Note:** All tests mock external calls (OpenAI, ServiceNow, Excel I/O). No real API keys are needed to run the test suite.

---

## 6. Docker Deployment

```bash
# Build and run with Docker Compose
cd multiagentsystem/flight_abuse_detection
cp .env.example .env   # fill in real keys

docker-compose up --build

# The API will be available at http://localhost:8000
# Logs and data are volume-mounted for persistence
```

To run in detached mode:
```bash
docker-compose up -d --build
```

To stop:
```bash
docker-compose down
```

---

## 7. Azure Functions Deployment

### Prerequisites
- Azure Functions Core Tools v4
- An Azure subscription with a Function App (Python 3.11, Consumption plan)

```bash
# 1. Install Azure Functions Core Tools
npm install -g azure-functions-core-tools@4

# 2. Login to Azure
az login

# 3. Create a Function App (if not already created)
az functionapp create \
  --name abuse-detection-fn \
  --resource-group myRG \
  --runtime python \
  --runtime-version 3.11 \
  --consumption-plan-location uksouth \
  --storage-account mystorageacct \
  --os-type linux

# 4. Deploy from the project root
cd multiagentsystem/flight_abuse_detection
func azure functionapp publish abuse-detection-fn

# 5. Set environment variables in Azure
az functionapp config appsettings set \
  --name abuse-detection-fn \
  --resource-group myRG \
  --settings \
    OPENAI_API_KEY=sk-... \
    SNOW_INSTANCE=https://yourinstance.service-now.com \
    SNOW_USER=... \
    SNOW_PASSWORD=... \
    BOOKING_API_URL=MOCK
```

The function will be triggered at:
```
GET/POST https://abuse-detection-fn.azurewebsites.net/api/abuse-detection/{pnr?}?code=<function-key>
```

---

## 8. Switching from Mock to Real Booking API

By default `BOOKING_API_URL=MOCK` in `.env`, which reads from `data/booking_api_responses.xlsx`.

To connect to a real booking API:

1. In `.env`, set:
   ```
   BOOKING_API_URL=https://your-booking-api.example.com
   BOOKING_API_KEY=your-real-api-key
   ```

2. The `get_booking_api_details` tool will automatically:
   - `GET {BOOKING_API_URL}/bookings/{booking_ref}`
   - Header: `Authorization: Bearer {BOOKING_API_KEY}`
   - Timeout: 10 seconds
   - Handle 404, 401, 500 gracefully with descriptive error strings

3. Restart the server — no code changes required.

---

## 9. Project Structure

```
flight_abuse_detection/
├── agents/
│   ├── orchestrator.py   — Agent 0: 5-step investigation + ServiceNow
│   ├── log_agent.py      — Agent 1: Amadeus log analysis
│   ├── excel_agent.py    — Agent 2: Booking database lookups
│   └── booking_agent.py  — Agent 3: Booking API + abuse signal analysis
├── tools/
│   ├── log_tools.py      — search_amadeus_logs StructuredTool
│   ├── excel_tools.py    — search_booking_database, get_agent_profile
│   ├── booking_tools.py  — get_booking_api_details, analyse_abuse_signals
│   └── servicenow_tools.py — create_snow_incident
├── entrypoints/
│   ├── app.py            — FastAPI app (process-request, chat, health)
│   └── azure_function/   — Azure Functions HTTP trigger
├── memory/
│   └── shared_state.py   — Per-conversation ConversationBufferWindowMemory
├── tests/                — pytest unit tests (all external calls mocked)
├── data/                 — booking_database.xlsx, booking_api_responses.xlsx
├── logs/                 — amadeus_app.log
├── scripts/
│   └── create_sample_data.py — Generates sample Excel data files
├── config.py             — Typed constants loaded from .env
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

---

## 10. Priority Matrix

| Condition | Priority |
|---|---|
| `abuse_score >= 80` OR `ERROR` in logs OR agent `SUSPENDED` | 1-Critical |
| `abuse_score >= 60` OR multiple `WARN` flags | 2-High |
| `abuse_score >= 30` OR single `WARN` flag | 3-Medium |
| No flags | 4-Low |

## 11. ServiceNow Assignment Groups

| Condition | Team |
|---|---|
| Score ≥ 80 / SEAT_BLOCKING / AGENT_SUSPENDED | Fraud & Revenue Integrity |
| CANCEL_REBOOK / PHANTOM_BOOKING | Revenue Management |
| NAME_CHANGE | Ticketing Operations |
| Score < 30 | General Support |
