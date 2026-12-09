# 🚀 Start Travel Agent NOW!

## Step 1: Open PowerShell in the microservices folder

```powershell
cd C:\Users\sujit\Desktop\mail\microservices
```

## Step 2: Start the agent

```powershell
docker-compose up -d travel-logistics-agent
```

Wait for it to start (about 10 seconds).

## Step 3: Check if it's running

```powershell
docker-compose ps travel-logistics-agent
```

You should see it's status as "Up" and healthy.

## Step 4: Check health

```powershell
curl http://localhost:8010/health
```

Expected response:
```json
{
  "status": "ok",
  "service": "travel-logistics-agent",
  "agent_role": "travel_logistics_agent"
}
```

## Step 5: Run the test suite

```powershell
python scripts\test_travel_agent.py
```

This will:
- Create 3 test travel tasks
- Run the agent on them
- Show you the results

## Step 6: Trigger the agent manually

```powershell
.\scripts\trigger_travel_agent.ps1
```

---

## If you get errors:

### Error: "port already in use"
```powershell
# Find what's using port 8010
netstat -ano | findstr :8010

# Stop the conflicting service or change the port
```

### Error: "Cannot connect to MongoDB"
```powershell
# Check if MongoDB is running
docker-compose ps mongo

# If not, start it
docker-compose up -d mongo
```

### Error: "Service won't start"
```powershell
# View the logs
docker-compose logs travel-logistics-agent

# Rebuild and start
docker-compose build travel-logistics-agent
docker-compose up -d travel-logistics-agent
```

---

## Alternative: Run all these commands at once

Copy and paste this into PowerShell:

```powershell
cd C:\Users\sujit\Desktop\mail\microservices
docker-compose up -d mongo redis
Start-Sleep -Seconds 5
docker-compose up -d travel-logistics-agent
Start-Sleep -Seconds 10
curl http://localhost:8010/health
python scripts\test_travel_agent.py
```

That's it! The agent will be running and processing travel tasks! ✅
