#!/usr/bin/env python3
"""Test client requirement detection accuracy"""
import re

def _looks_like_client_requirement_post(text: str) -> bool:
    return bool(
        re.search(r'\b(need|needs|needed|looking (?:out )?for|require|requires|required|requirements?|hiring|seeking)\b', text, re.IGNORECASE)
        and re.search(r'\b(trainers?|instructors?|training|facilitators?)\b', text, re.IGNORECASE)
    )

# Test cases
test_texts = [
    ('Looking for Python trainer for corporate training', True),
    ('Need AWS instructor for 3-day workshop', True),
    ('Required: DevOps trainer for Bangalore location', True),
    ('Seeking technical trainers for cloud computing', True),
    ('Hiring: Full stack trainer needed urgently', True),
    ('Requirements: Java corporate training facilitator', True),
    ('We require a SAP trainer for our company', True),
    ('Looking out for experienced React trainer', True),
    ('Needs: Kubernetes training for team', True),
    ('I am a Python trainer with 10 years experience', False),
    ('DevOps engineer looking for job opportunities', False),
    ('Trainer profile: Corporate AWS instructor', False),
    ('Experienced Java developer seeking new role', False),
]

print('=== Client Requirement Detection Test ===\n')
correct = 0
total = len(test_texts)

for text, expected in test_texts:
    result = _looks_like_client_requirement_post(text)
    is_correct = result == expected
    correct += is_correct
    emoji = '✅' if is_correct else '❌'
    print(f'{emoji} "{text}"')
    print(f'   Expected: {expected}, Got: {result}\n')

accuracy = (correct / total) * 100
print('='*60)
print(f'Accuracy: {correct}/{total} = {accuracy:.1f}%')
print(f'Status: {"EXCELLENT" if accuracy >= 90 else "NEEDS IMPROVEMENT"}')
