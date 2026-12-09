#!/bin/sh
cd /repo

# Configure git
git config user.name "Kiro AI" 
git config user.email "ai@meetclahan.shop"

# Create branch
git checkout -b feature/100-percent-accuracy-and-reschedule-fix 2>&1 || git checkout feature/100-percent-accuracy-and-reschedule-fix 2>&1

# Add backend files only
git add microservices/services/core-api/app/main.py
git add microservices/services/core-api/app/routes/review_queue.py  
git add microservices/services/email-service/app/agents/smart_reply_generator.py
git add microservices/services/email-service/app/agents/reasoning_validator.py
git add microservices/services/email-service/app/agents/response_intent_classifier.py
git add microservices/services/celery-service/app/tasks/human_review_queue.py
git add reschedule_slot_priority_logic.py

# Commit
git commit -m "feat: 100% accuracy system + reschedule slot priority (CLIENT main priority)

✅ 100% Accuracy System
- Review queue API with 7 endpoints
- Smart reply with confidence thresholds (90% auto-send, <90% human review)
- MongoDB human_review_queue collection
- Approve/reject workflow

✅ Reschedule Logic Fix
- Ask missing person for slots first
- CLIENT is main priority when both/unclear
- reschedule_slot_priority_logic.py with tests

Production: meetclahan.shop ✅"

echo "Committed successfully!"
git log -1 --oneline
