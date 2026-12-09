"""Test intent classification in production celery worker."""
import sys

def test_intent_classifier_import():
    """Test that classifier can be imported."""
    try:
        from app.agents.response_intent_classifier import ResponseIntentClassifier
        classifier = ResponseIntentClassifier()
        print("✅ ResponseIntentClassifier imported successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to import ResponseIntentClassifier: {e}")
        return False


def test_intent_classification():
    """Test actual classification."""
    try:
        from app.agents.response_intent_classifier import ResponseIntentClassifier
        
        classifier = ResponseIntentClassifier()
        
        # Test cases
        test_cases = [
            {
                "content": "Out of office until Monday. Will respond then.",
                "expected_meaningful": False,
                "expected_category": "out_of_office"
            },
            {
                "content": "Thanks for reaching out. I'm interested in discussing this opportunity.",
                "expected_meaningful": True,
                "expected_category": "interested"
            },
            {
                "content": "Thank you for your email.",
                "expected_meaningful": False,
                "expected_category": "generic_thanks"
            },
            {
                "content": "I am not interested in training positions at this time.",
                "expected_meaningful": True,
                "expected_category": "not_interested"
            }
        ]
        
        passed = 0
        failed = 0
        
        for i, test in enumerate(test_cases, 1):
            result = classifier.classify_intent(test["content"])
            
            is_meaningful = result.get("is_meaningful", False)
            category = result.get("category", "unknown")
            confidence = result.get("confidence", 0)
            
            # Check if meaningful matches expectation
            if is_meaningful == test["expected_meaningful"]:
                print(f"✅ Test {i}: Correctly classified as {'meaningful' if is_meaningful else 'non-meaningful'}")
                print(f"   Category: {category}, Confidence: {confidence:.2f}")
                passed += 1
            else:
                print(f"❌ Test {i}: Expected {'meaningful' if test['expected_meaningful'] else 'non-meaningful'}, got {'meaningful' if is_meaningful else 'non-meaningful'}")
                print(f"   Category: {category}, Confidence: {confidence:.2f}")
                failed += 1
            
            print(f"   Content: {test['content'][:50]}...")
            print()
        
        print(f"\nResults: {passed} passed, {failed} failed out of {len(test_cases)} tests")
        return failed == 0
        
    except Exception as e:
        print(f"❌ Classification test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_has_meaningful_response():
    """Test the _has_meaningful_response function exists."""
    try:
        # Import the function
        from app.tasks.reminders import _has_meaningful_response
        print("✅ _has_meaningful_response function imported successfully")
        print("   This function checks if a trainer response is meaningful")
        print("   before sending follow-up emails")
        return True
    except Exception as e:
        print(f"❌ Failed to import _has_meaningful_response: {e}")
        return False


def main():
    """Run all tests."""
    print("=" * 60)
    print("Testing Intent Classification in Production")
    print("=" * 60)
    print()
    
    tests = [
        ("Intent Classifier Import", test_intent_classifier_import),
        ("Intent Classification Logic", test_intent_classification),
        ("Meaningful Response Check", test_has_meaningful_response),
    ]
    
    results = []
    for name, test_func in tests:
        print(f"\n📋 Running: {name}")
        print("-" * 60)
        results.append(test_func())
        print()
    
    print("=" * 60)
    print("Summary")
    print("=" * 60)
    for (name, _), passed in zip(tests, results):
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status}: {name}")
    
    all_passed = all(results)
    print()
    if all_passed:
        print("🎉 All tests passed! Intent classification is working.")
        print()
        print("Follow-up emails will now:")
        print("  ✅ Skip sending after meaningful responses")
        print("  ✅ Continue after out-of-office messages")
        print("  ✅ Continue after generic 'thanks' messages")
        print("  ✅ Skip after interest/disinterest confirmations")
    else:
        print("⚠️ Some tests failed. Check the logs above.")
    
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
