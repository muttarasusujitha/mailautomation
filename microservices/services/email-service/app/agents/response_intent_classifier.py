"""Response Intent Classifier for Follow-up Detection.

Classifies trainer/client email responses to determine if they are meaningful
responses or automated/generic replies that should not stop follow-ups.
"""
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ResponseIntentClassifier:
    """Classify email responses to determine if they are meaningful."""
    
    # Meaningful response patterns
    MEANINGFUL_PATTERNS = {
        "availability_confirmed": [
            r"\b(i am available|i'm available|available on|can do|works for me|confirmed|yes,?\s*i can)\b",
            r"\b(these dates? (?:work|are fine|suit me)|those times? work)\b",
            r"\b(let'?s proceed|let'?s go ahead|ready to start|looking forward)\b",
        ],
        "dates_provided": [
            r"\b(available (?:on|from)|free (?:on|from))\b.*\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{1,2}[/-]\d{1,2})\b",
            r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b.*\b(available|free|works?)\b",
            r"\b(\d{1,2}(?:st|nd|rd|th)?)\s+(?:to|and|-)\s+(\d{1,2}(?:st|nd|rd|th)?)\b",
        ],
        "interested": [
            r"\b(interested|keen|would like to|want to|happy to|glad to|pleased to)\b",
            r"\b(sounds? good|looks? good|perfect|great|excellent)\b",
            r"\b(please (?:share|send)|kindly (?:share|send)|could you send)\b.*\b(details|requirement|information)\b",
        ],
        "questions": [
            r"\b(what|when|where|who|how|which)\b.*\?",
            r"\b(could you|can you|please clarify|need to know|want to understand)\b",
            r"\b(more (?:details|information)|additional (?:details|information))\b",
        ],
        "negotiating": [
            r"\b(rate|budget|commercial|payment|fee)\b",
            r"\b(can (?:we|you) (?:discuss|negotiate))\b",
            r"\b(what(?:'s| is) the|how much)\b",
        ],
    }
    
    # Automated/generic response patterns (NOT meaningful)
    AUTOMATED_PATTERNS = {
        "out_of_office": [
            r"\b(out of (?:the )?office|away from (?:the )?office|on leave|on vacation)\b",
            r"\b(automatic reply|auto(?:mated)? response|away message)\b",
            r"\b(will (?:be )?back on|returning on|back in office)\b",
            r"\b(limited access to email|not checking email)\b",
        ],
        "auto_reply": [
            r"^(?:this is an )?auto(?:matic|mated)? reply",
            r"\[AUTO(?:MATIC)?\s*(?:REPLY|RESPONSE)\]",
            r"do not reply to this (?:email|message)",
            r"this (?:email|message) was (?:sent|generated) automatically",
        ],
        "not_available": [
            r"\b(not available|unavailable|won'?t be available)\b",
            r"\b(not interested|no(?:t)? thank you|pass on this)\b",
            r"\b(fully booked|no capacity|schedule(?:d)? full)\b",
            r"\b(cannot (?:do|take)|can'?t (?:do|take)|unable to)\b",
        ],
        "generic_thanks": [
            r"^thanks?\.?\s*$",
            r"^thank you\.?\s*$",
            r"^(?:ok|okay)\.?\s*$",
            r"^noted\.?\s*$",
        ],
    }
    
    def __init__(self, llm_client=None, use_llm=True):
        """Initialize classifier.
        
        Args:
            llm_client: Optional LLM client for complex cases
            use_llm: Whether to use LLM fallback for uncertain cases
        """
        self.llm_client = llm_client
        self.use_llm = use_llm
    
    def classify_intent(self, email_content: str, use_llm_fallback: bool = True) -> Dict[str, Any]:
        """Classify email response intent.
        
        Args:
            email_content: Email content to classify
            use_llm_fallback: Use LLM if pattern matching is uncertain
            
        Returns:
            Dict with intent, is_meaningful, confidence, and reasoning
        """
        email_lower = email_content.lower().strip()
        
        # Quick checks for empty or very short emails
        if len(email_lower) < 10:
            return {
                "intent": "too_short",
                "is_meaningful": False,
                "confidence": 1.0,
                "method": "pattern_matching",
                "reasoning": "Email is too short to be meaningful"
            }
        
        # Step 1: Check for automated patterns (high priority)
        automated_result = self._check_automated_patterns(email_lower)
        if automated_result:
            return automated_result
        
        # Step 2: Check for meaningful patterns
        meaningful_result = self._check_meaningful_patterns(email_lower)
        if meaningful_result and meaningful_result["confidence"] >= 0.8:
            return meaningful_result
        
        # Step 3: Use LLM for uncertain cases
        if use_llm_fallback and self.use_llm and self.llm_client:
            try:
                llm_result = self._classify_with_llm(email_content)
                if llm_result["confidence"] >= 0.7:
                    return llm_result
            except Exception as e:
                logger.warning(f"LLM classification failed: {e}")
        
        # Step 4: Default decision based on content length and patterns
        # Longer emails with specific content are more likely meaningful
        word_count = len(email_lower.split())
        has_question = "?" in email_content
        has_specific_words = any(
            word in email_lower 
            for word in ["training", "dates", "schedule", "available", "rate", "details"]
        )
        
        if word_count > 30 and (has_question or has_specific_words):
            return {
                "intent": "likely_meaningful",
                "is_meaningful": True,
                "confidence": 0.7,
                "method": "heuristic",
                "reasoning": "Longer email with relevant content"
            }
        
        # Default: consider short responses without clear patterns as not meaningful
        return {
            "intent": "unclear",
            "is_meaningful": False,
            "confidence": 0.5,
            "method": "default",
            "reasoning": "No clear patterns detected, defaulting to not meaningful"
        }
    
    def _check_automated_patterns(self, email_lower: str) -> Optional[Dict[str, Any]]:
        """Check if email matches automated response patterns.
        
        Returns:
            Result dict if matched, None otherwise
        """
        for intent, patterns in self.AUTOMATED_PATTERNS.items():
            for pattern in patterns:
                if re.search(pattern, email_lower, re.IGNORECASE):
                    return {
                        "intent": intent,
                        "is_meaningful": False,
                        "confidence": 0.95,
                        "method": "pattern_matching",
                        "reasoning": f"Matched automated pattern: {intent}",
                        "matched_pattern": pattern
                    }
        return None
    
    def _check_meaningful_patterns(self, email_lower: str) -> Optional[Dict[str, Any]]:
        """Check if email matches meaningful response patterns.
        
        Returns:
            Result dict if matched, None otherwise
        """
        matched_intents = []
        
        for intent, patterns in self.MEANINGFUL_PATTERNS.items():
            for pattern in patterns:
                if re.search(pattern, email_lower, re.IGNORECASE):
                    matched_intents.append({
                        "intent": intent,
                        "pattern": pattern
                    })
        
        if matched_intents:
            # Return the first (strongest) match
            primary = matched_intents[0]
            return {
                "intent": primary["intent"],
                "is_meaningful": True,
                "confidence": 0.9,
                "method": "pattern_matching",
                "reasoning": f"Matched meaningful pattern: {primary['intent']}",
                "matched_pattern": primary["pattern"],
                "all_matches": [m["intent"] for m in matched_intents]
            }
        
        return None
    
    def _classify_with_llm(self, email_content: str) -> Dict[str, Any]:
        """Use LLM to classify uncertain cases.
        
        Args:
            email_content: Email content
            
        Returns:
            Classification result
        """
        prompt = f"""Classify this email response from a trainer/client.

Email:
---
{email_content}
---

Determine if this is a MEANINGFUL response that shows engagement, or an AUTOMATED/GENERIC response.

MEANINGFUL responses include:
- Confirming availability or dates
- Providing requested information
- Asking relevant questions
- Expressing interest
- Negotiating terms
- Requesting more details

AUTOMATED/GENERIC responses include:
- Out of office messages
- Auto-replies
- Generic "thanks" or "noted"
- Clear rejections ("not available", "not interested")
- Vacation messages

Analyze and respond ONLY with this JSON:
{{
  "intent": "availability_confirmed|dates_provided|interested|questions|negotiating|out_of_office|auto_reply|not_available|generic_thanks",
  "is_meaningful": true or false,
  "confidence": 0.0-1.0,
  "reasoning": "brief explanation"
}}
"""
        
        try:
            from shared.openai_client import chat_completion_create
            
            response = chat_completion_create(
                self.llm_client,
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "You are an email intent classifier. Respond only with valid JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=200
            )
            
            result_text = response.choices[0].message.content.strip()
            
            # Extract JSON
            if "```json" in result_text:
                result_text = result_text.split("```json")[1].split("```")[0].strip()
            elif "```" in result_text:
                result_text = result_text.split("```")[1].split("```")[0].strip()
            
            import json
            result = json.loads(result_text)
            result["method"] = "llm"
            
            logger.info(f"LLM classified as: {result['intent']} (meaningful={result['is_meaningful']})")
            return result
            
        except Exception as e:
            logger.error(f"LLM classification error: {e}")
            raise
    
    def is_meaningful_response(self, email_content: str) -> bool:
        """Simple boolean check if response is meaningful.
        
        Args:
            email_content: Email content
            
        Returns:
            True if meaningful, False otherwise
        """
        result = self.classify_intent(email_content)
        return result["is_meaningful"]


def create_response_classifier(llm_client=None) -> ResponseIntentClassifier:
    """Factory function to create a response classifier.
    
    Args:
        llm_client: Optional LLM client
        
    Returns:
        ResponseIntentClassifier instance
    """
    if llm_client is None:
        try:
            from shared.openai_client import get_openai_client
            llm_client = get_openai_client()
        except Exception as e:
            logger.warning(f"Could not create LLM client: {e}")
            llm_client = None
    
    return ResponseIntentClassifier(llm_client, use_llm=llm_client is not None)


# Global instance
_classifier = None


def get_response_classifier() -> ResponseIntentClassifier:
    """Get or create global classifier instance.
    
    Returns:
        ResponseIntentClassifier singleton
    """
    global _classifier
    if _classifier is None:
        _classifier = create_response_classifier()
    return _classifier
