@echo off
echo ============================================
echo Starting Travel Logistics Agent
echo ============================================
echo.

cd /d %~dp0

echo [1/5] Starting MongoDB and Redis...
docker-compose up -d mongo redis
timeout /t 5 /nobreak >nul

echo [2/5] Starting Travel Logistics Agent...
docker-compose up -d travel-logistics-agent
timeout /t 10 /nobreak >nul

echo [3/5] Checking agent health...
curl -s http://localhost:8010/health
echo.
echo.

echo [4/5] Checking agent status...
docker-compose ps travel-logistics-agent
echo.

echo [5/5] Agent is ready!
echo.
echo ============================================
echo Travel Logistics Agent Started Successfully!
echo ============================================
echo.
echo Next steps:
echo   1. Run tests: python scripts\test_travel_agent.py
echo   2. Trigger agent: .\scripts\trigger_travel_agent.ps1
echo   3. View logs: docker-compose logs -f travel-logistics-agent
echo.
echo Press any key to view logs...
pause >nul
docker-compose logs -f travel-logistics-agent
