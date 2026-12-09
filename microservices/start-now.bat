@echo off
cd /d %~dp0
docker-compose up -d travel-logistics-agent
timeout /t 10 /nobreak
docker-compose ps travel-logistics-agent
curl http://localhost:8010/health
