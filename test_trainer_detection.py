#!/usr/bin/env python3
"""Test trainer detection logic"""
import re

def _looks_like_client_requirement_post(text: str) -> bool:
    return bool(
        re.search(r'\b(need|needs|needed|looking (?:out )?for|require|requires|required|requirements?|hiring|seeking)\b', text, re.IGNORECASE)
        and re.search(r'\b(trainers?|instructors?|training|facilitators?)\b', text, re.IGNORECASE)
    )

# Test trainer posts vs client posts
test_posts = [
    # TRAINERS (should be kept for trainer search)
    ('I am an experienced Python trainer with 10 years experience', 'TRAINER', True),
    ('Python corporate trainer available for training projects', 'TRAINER', True),
    ('Trainer profile: 15+ years AWS instructor experience', 'TRAINER', True),
    ('Experienced DevOps training consultant and facilitator', 'TRAINER', True),
    ('Technical trainer specializing in cloud computing', 'TRAINER', True),
    ('Freelance Python instructor for corporate training', 'TRAINER', True),
    
    # CLIENTS (should be filtered out from trainer search)
    ('Need Python trainer for corporate workshop', 'CLIENT', False),
    ('Looking for AWS instructor for team training', 'CLIENT', False),
    ('Required: DevOps trainer in Bangalore', 'CLIENT', False),
    
    # JOB SEEKERS (should be filtered)
    ('Looking for job as Python developer', 'JOB_SEEKER', False),
    ('Actively seeking new opportunities as engineer', 'JOB_SEEKER', False),
]

print('=== Trainer Search Detection Test ===\n')

correct = 0
total = len(test_posts)

for text, post_type, should_keep in test_posts:
    is_client = _looks_like_client_requirement_post(text.lower())
    has_trainer_keyword = bool(re.search(r'\b(trainer|instructor|training|facilitator|coach)\b', text.lower(), re.IGNORECASE))
    has_job_seeker_keyword = bool(re.search(r'\b(actively seeking|job seeker|looking for job|open to work)\b', text.lower(), re.IGNORECASE))
    
    # For trainer search: keep if has trainer keywords AND NOT client requirement AND NOT job seeker
    would_keep = has_trainer_keyword and not is_client and not has_job_seeker_keyword
    
    is_correct = would_keep == should_keep
    correct += is_correct
    
    emoji = '✅' if is_correct else '❌'
    print(f'{emoji} {post_type}: "{text}"')
    print(f'   Expected: Keep={should_keep}, Got: Keep={would_keep}')
    print(f'   Details: HasTrainer={has_trainer_keyword}, IsClient={is_client}, IsJobSeeker={has_job_seeker_keyword}\n')

accuracy = (correct / total) * 100
print('='*70)
print(f'Accuracy: {correct}/{total} = {accuracy:.1f}%')
print(f'Status: {"EXCELLENT" if accuracy >= 90 else "NEEDS IMPROVEMENT"}')
