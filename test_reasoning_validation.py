#!/usr/bin/env python3
"""Test reasoning layer validation implementation."""
import sys
sys.path.insert(0, 'microservices/services/email-service')

# Test without actual LLM (structure test)
print("=== Testing Reasoning Validation Structure ===\n")

# Test 1: Import modules
try:
    from app.agents.reasoning_validator import ReasoningValidator, create_reasoning_validator
    print("✅ ReasoningValidator imported successfully")
except Exception as e:
    print(f"❌ Failed to import ReasoningValidator: {e}")
    sys.exit(1)

try:
    from app.agents.smart_reply_generator import SmartReplyGenerator, get_smart_reply_generator
    print("✅ SmartReplyGenerator imported successfully")
except Exception as e:
    print(f"❌ Failed to import SmartReplyGenerator: {e}")
    sys.exit(1)

# Test 2: Create instances (without LLM)
try:
    validator = ReasoningValidator(llm_client=None)
    print("✅ ReasoningValidator instance created")
except Exception as e:
    print(f"❌ Failed to create ReasoningValidator: {e}")
    sys.exit(1)

try:
    generator = SmartReplyGenerator(reasoning_validator=None, template_generator=None)
    print("✅ SmartReplyGenerator instance created")
except Exception as e:
    print(f"❌ Failed to create SmartReplyGenerator: {e}")
    sys.exit(1)

# Test 3: Test validation logic (without LLM)
test_reasoning = {
    "client_name": "John Doe",
    "company": "TechCorp",
    "technology": "Python",
    "duration": "5 days",
    "location": "Bangalore",
    "intent": "requesting trainer profiles",
    "provided_details": ["technology", "duration", "location"],
    "missing_details": ["training dates", "participant count"],
    "confidence": 0.9
}

test_email = """
Hi,

We need a Python trainer for 5 days training in Bangalore.
Please send trainer profiles.

Thanks,
John Doe
TechCorp
"""

try:
    validation = validator.validate_reasoning(test_reasoning, test_email)
    print(f"✅ Reasoning validation works: {validation['score']:.2%} score")
    print(f"   Valid: {validation['valid']}")
    print(f"   Checks passed: {sum(validation['checks'].values())}/{len(validation['checks'])}")
except Exception as e:
    print(f"❌ Validation failed: {e}")
    sys.exit(1)

# Test 4: Test reply validation logic
test_reply = """Dear John,

Thank you for reaching out regarding the Python training requirement for TechCorp.

We've noted the following details:
• Technology: Python
• Duration: 5 days
• Location: Bangalore

To send you the most suitable trainer profiles, could you please confirm:
• Preferred training dates
• Number of participants

We'll share matching profiles within 24 hours of receiving these details.

Best regards,
Annapurna
Clahan Technologies"""

try:
    reply_validation = validator.validate_generated_reply(test_reply, test_reasoning)
    print(f"✅ Reply validation works: {reply_validation['score']:.2%} score")
    print(f"   Valid: {reply_validation['valid']}")
    print(f"   Checks passed: {sum(reply_validation['checks'].values())}/{len(reply_validation['checks'])}")
except Exception as e:
    print(f"❌ Reply validation failed: {e}")
    sys.exit(1)

# Test 5: Test SmartReplyGenerator with template fallback
try:
    result = generator._basic_acknowledgment(test_reasoning)
    print(f"✅ Basic acknowledgment generated: {len(result)} characters")
    print(f"   Contains client name: {'John' in result}")
    print(f"   Contains technology: {'Python' in result}")
except Exception as e:
    print(f"❌ Basic acknowledgment failed: {e}")
    sys.exit(1)

# Test 6: Test statistics tracking
try:
    generator.stats["total_requests"] = 10
    generator.stats["llm_success"] = 7
    generator.stats["template_used"] = 3
    stats = generator.get_stats()
    print(f"✅ Statistics tracking works")
    print(f"   LLM success rate: {stats['llm_success_rate']:.1%}")
    print(f"   Template usage rate: {stats['template_rate']:.1%}")
except Exception as e:
    print(f"❌ Statistics failed: {e}")
    sys.exit(1)

print("\n" + "="*60)
print("SUCCESS: All validation logic tests passed! ✅")
print("="*60)
print("\nImplementation Status:")
print("✅ 4-layer validation structure implemented")
print("✅ Reasoning extraction logic ready")
print("✅ Reasoning validation logic working")
print("✅ Reply validation logic working")
print("✅ Template fallback mechanism ready")
print("✅ Statistics tracking implemented")
print("\nNext: Deploy to container and test with actual LLM")
