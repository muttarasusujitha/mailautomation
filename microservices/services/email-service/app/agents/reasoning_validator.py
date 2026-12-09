"""Reasoning Layer Validation for LLM Email Replies.

This module implements a 4-layer validation system to ensure LLM-generated
email replies are accurate and safe before sending.
"""
import json
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ReasoningValidator:
    """Validates LLM reasoning before generating email replies."""
    
    def __init__(self, llm_client=None):
        """Initialize validator with LLM client."""
        self.llm_client = llm_client
        self.validation_threshold = 0.8  # 80% checks must pass
    
    def extract_reasoning(self, email_content: str, sender_name: str = "") -> Dict[str, Any]:
        """Layer 1: Extract LLM's reasoning about the email.
        
        Args:
            email_content: The email to analyze
            sender_name: Sender's name from email headers
            
        Returns:
            Dict with extracted reasoning and metadata
        """
        prompt = f"""You are analyzing a training requirement email. Think step by step.

Email:
---
{email_content}
---

Extract and reason about these elements:

1. CLIENT INFORMATION
   - Who is sending this? (name from signature or {sender_name})
   - Company name if mentioned
   - Role if mentioned
   
2. TRAINING REQUIREMENT
   - Technology/domain requested (exact words from email)
   - Training duration (days/hours/weeks)
   - Location or mode (onsite/online/remote/city name)
   - Number of participants if mentioned
   
3. CLIENT INTENT
   - What is the client asking for?
   - Are they requesting trainer profiles?
   - Are they confirming dates/details?
   - Are they asking specific questions?
   
4. PROVIDED DETAILS
   - What information DID the client provide?
   - List all confirmed details
   
5. MISSING INFORMATION
   - What details are NOT mentioned?
   - What do we need to ask?
   - List only genuinely missing items

Provide response as JSON:
{{
  "client_name": "extracted name",
  "company": "company name or empty",
  "role": "role or empty",
  "technology": "exact technology mentioned",
  "duration": "X days/hours/weeks or empty",
  "duration_days": number or null,
  "location": "city/online/onsite or empty",
  "participant_count": number or null,
  "mode": "onsite/online/hybrid or empty",
  "intent": "clear description of what client wants",
  "provided_details": ["detail1", "detail2"],
  "missing_details": ["missing1", "missing2"],
  "confidence": 0.0-1.0,
  "reasoning_summary": "one sentence explaining the analysis"
}}

Only respond with valid JSON, no other text.
"""
        
        try:
            if not self.llm_client:
                raise ValueError("LLM client not initialized")
            
            from shared.openai_client import chat_completion_create
            
            response = chat_completion_create(
                self.llm_client,
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "You are a precise email analyzer. Always respond with valid JSON only."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,  # Low temperature for consistency
                max_tokens=1000
            )
            
            reasoning_text = response.choices[0].message.content.strip()
            
            # Extract JSON from response (handle markdown code blocks)
            if "```json" in reasoning_text:
                reasoning_text = reasoning_text.split("```json")[1].split("```")[0].strip()
            elif "```" in reasoning_text:
                reasoning_text = reasoning_text.split("```")[1].split("```")[0].strip()
            
            reasoning = json.loads(reasoning_text)
            
            logger.info(f"Extracted reasoning: {reasoning.get('reasoning_summary', 'N/A')}")
            return reasoning
            
        except Exception as e:
            logger.error(f"Reasoning extraction failed: {e}")
            # Return minimal reasoning for fallback
            return {
                "client_name": sender_name or "Client",
                "technology": "training",
                "intent": "requesting information",
                "confidence": 0.0,
                "error": str(e)
            }
    
    def validate_reasoning(self, reasoning: Dict[str, Any], original_email: str) -> Dict[str, Any]:
        """Layer 2: Validate extracted reasoning against actual email.
        
        Args:
            reasoning: The extracted reasoning from Layer 1
            original_email: Original email content
            
        Returns:
            Validation result with score and detailed checks
        """
        checks = {}
        email_lower = original_email.lower()
        
        # Check 1: Technology mentioned in email
        tech = str(reasoning.get("technology", "")).lower().strip()
        if tech and tech != "training":
            checks["technology_in_email"] = tech in email_lower
        else:
            checks["technology_in_email"] = True  # Neutral if not specified
        
        # Check 2: Duration format valid
        duration = str(reasoning.get("duration", "")).strip()
        duration_pattern = r'\b(\d+)\s*(day|hour|week)s?\b'
        if duration:
            checks["duration_valid"] = bool(re.search(duration_pattern, duration, re.IGNORECASE))
        else:
            checks["duration_valid"] = True  # Neutral if not specified
        
        # Check 3: Client name looks valid
        client_name = str(reasoning.get("client_name", "")).strip()
        checks["client_name_valid"] = (
            len(client_name) > 2 and 
            "@" not in client_name and
            client_name.lower() not in ["client", "user", "sender", "unknown", "n/a"]
        )
        
        # Check 4: Intent makes sense
        intent = str(reasoning.get("intent", "")).lower()
        valid_intent_keywords = [
            "request", "asking", "need", "require", "want", "looking for",
            "confirm", "clarify", "question", "inquiry", "interested"
        ]
        checks["intent_valid"] = any(keyword in intent for keyword in valid_intent_keywords)
        
        # Check 5: Missing details is a reasonable list
        missing = reasoning.get("missing_details", [])
        checks["missing_details_valid"] = (
            isinstance(missing, list) and 
            0 <= len(missing) <= 10
        )
        
        # Check 6: Provided details exist
        provided = reasoning.get("provided_details", [])
        checks["provided_details_valid"] = isinstance(provided, list) and len(provided) > 0
        
        # Check 7: Confidence score is reasonable
        confidence = reasoning.get("confidence", 0.0)
        checks["confidence_reasonable"] = 0.3 <= confidence <= 1.0
        
        # Calculate overall validation score
        score = sum(checks.values()) / len(checks)
        is_valid = score >= self.validation_threshold
        
        logger.info(f"Reasoning validation: {score:.2%} valid={is_valid}")
        
        return {
            "valid": is_valid,
            "score": score,
            "checks": checks,
            "reasoning": reasoning,
            "threshold": self.validation_threshold
        }
    
    def generate_reply_with_reasoning(
        self,
        reasoning: Dict[str, Any],
        sender_name: str = "Annapurna"
    ) -> str:
        """Layer 3: Generate reply using validated reasoning.
        
        Args:
            reasoning: Validated reasoning from Layer 2
            sender_name: Name to use in signature
            
        Returns:
            Generated email reply
        """
        client_name = reasoning.get("client_name", "Client")
        technology = reasoning.get("technology", "training")
        duration = reasoning.get("duration", "")
        location = reasoning.get("location", "")
        missing_details = reasoning.get("missing_details", [])
        provided_details = reasoning.get("provided_details", [])
        
        # Build context for reply generation
        context_parts = []
        if technology and technology != "training":
            context_parts.append(f"Technology: {technology}")
        if duration:
            context_parts.append(f"Duration: {duration}")
        if location:
            context_parts.append(f"Location: {location}")
        
        context_text = "\n• ".join(context_parts) if context_parts else "your training requirement"
        
        missing_text = ""
        if missing_details:
            missing_list = "\n".join(f"• {detail}" for detail in missing_details[:5])
            missing_text = f"\n\nTo send you the most suitable trainer profiles, could you please confirm:\n{missing_list}"
        
        prompt = f"""You are {sender_name} from Clahan Technologies, writing a professional training requirement reply.

VALIDATED ANALYSIS (this is correct ✓):
- Client: {client_name}
- Technology: {technology}
- Duration: {duration or 'Not specified'}
- Location: {location or 'Not specified'}
- Provided details: {', '.join(provided_details) if provided_details else 'Basic requirement'}
- Missing: {', '.join(missing_details) if missing_details else 'None'}

Write a professional reply that:
1. Addresses {client_name} by name
2. Thanks them for reaching out
3. Acknowledges the {technology} training requirement
4. Confirms the details they provided: {context_text}
5. Requests missing information if needed
6. States clear next steps (send profiles within 24 hours)
7. Signs off as {sender_name}, Clahan Technologies

IMPORTANT RULES:
- Use EXACT names and technologies from the analysis above
- Keep it concise: 100-150 words
- Professional but friendly tone
- Use bullet points for lists
- No placeholders like [name] or {{detail}}
- Include specific next steps
- End with proper signature

Write the reply now:
"""
        
        try:
            from shared.openai_client import chat_completion_create
            
            response = chat_completion_create(
                self.llm_client,
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "You are a professional training coordinator writing clear, concise emails."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=500
            )
            
            reply = response.choices[0].message.content.strip()
            logger.info(f"Generated reply: {len(reply)} characters")
            return reply
            
        except Exception as e:
            logger.error(f"Reply generation failed: {e}")
            raise
    
    def validate_generated_reply(
        self,
        reply: str,
        reasoning: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Layer 4: Validate generated reply matches reasoning.
        
        Args:
            reply: The generated email reply
            reasoning: Original reasoning to verify against
            
        Returns:
            Validation result with detailed checks
        """
        reply_lower = reply.lower()
        checks = {}
        
        # Check 1: Contains client name
        client_name = str(reasoning.get("client_name", "")).strip()
        if client_name and client_name.lower() != "client":
            checks["has_client_name"] = client_name.lower() in reply_lower
        else:
            checks["has_client_name"] = True  # Neutral if no specific name
        
        # Check 2: Contains technology
        technology = str(reasoning.get("technology", "")).strip().lower()
        if technology and technology != "training":
            checks["has_technology"] = technology in reply_lower
        else:
            checks["has_technology"] = True  # Neutral if generic
        
        # Check 3: Contains duration if specified
        duration = str(reasoning.get("duration", "")).strip()
        if duration:
            # Look for the number of days/hours
            duration_match = re.search(r'(\d+)', duration)
            if duration_match:
                checks["has_duration"] = duration_match.group(1) in reply
            else:
                checks["has_duration"] = True
        else:
            checks["has_duration"] = True  # Neutral if not specified
        
        # Check 4: Requests missing details
        missing_details = reasoning.get("missing_details", [])
        if missing_details:
            # Check if reply mentions needing more information
            checks["requests_missing"] = bool(re.search(
                r'\b(please|could you|confirm|clarify|share|send|provide)\b',
                reply_lower
            ))
        else:
            checks["requests_missing"] = True  # No missing details
        
        # Check 5: Has clear next steps
        checks["has_next_steps"] = bool(re.search(
            r'\b(will|shall|within|by|send|share|profiles|follow up|get back|update)\b',
            reply_lower
        ))
        
        # Check 6: Reasonable length
        word_count = len(reply.split())
        checks["reasonable_length"] = 50 <= word_count <= 300
        
        # Check 7: Has proper signature
        checks["has_signature"] = bool(re.search(
            r'\b(regards|sincerely|thanks|best|clahan|annapurna|murali)\b',
            reply_lower
        ))
        
        # Check 8: No placeholders
        checks["no_placeholders"] = not bool(re.search(
            r'\[.*?\]|\{.*?\}|<.*?>|XXX|TODO|FIXME',
            reply
        ))
        
        # Check 9: Professional tone (no informal language)
        informal_patterns = [
            r'\b(hey|yo|gonna|wanna|lemme|kinda|sorta|yeah|yep|nope)\b',
            r'!!!',  # Multiple exclamation marks
            r'\?{2,}',  # Multiple question marks
        ]
        checks["professional_tone"] = not any(
            re.search(pattern, reply_lower) for pattern in informal_patterns
        )
        
        # Calculate score
        score = sum(checks.values()) / len(checks)
        is_valid = score >= 0.75  # Need 75% of checks to pass
        
        logger.info(f"Reply validation: {score:.2%} valid={is_valid}")
        
        return {
            "valid": is_valid,
            "score": score,
            "checks": checks,
            "word_count": word_count
        }
    
    def generate_with_validation(
        self,
        email_content: str,
        sender_name: str = "",
        sender_signature: str = "Annapurna"
    ) -> Dict[str, Any]:
        """Complete pipeline: reasoning extraction + validation + reply generation.
        
        Args:
            email_content: Email to reply to
            sender_name: Sender's name from headers
            sender_signature: Name for reply signature
            
        Returns:
            Dict with reply, method used, and validation scores
        """
        try:
            # Layer 1: Extract reasoning
            reasoning = self.extract_reasoning(email_content, sender_name)
            
            # Check for extraction errors
            if "error" in reasoning or reasoning.get("confidence", 0) < 0.3:
                return {
                    "success": False,
                    "method": "reasoning_extraction_failed",
                    "error": reasoning.get("error", "Low confidence in extraction"),
                    "reasoning": reasoning
                }
            
            # Layer 2: Validate reasoning
            validation = self.validate_reasoning(reasoning, email_content)
            
            if not validation["valid"]:
                return {
                    "success": False,
                    "method": "reasoning_validation_failed",
                    "reasoning": reasoning,
                    "validation": validation
                }
            
            # Layer 3: Generate reply
            reply = self.generate_reply_with_reasoning(reasoning, sender_signature)
            
            # Layer 4: Validate generated reply
            reply_validation = self.validate_generated_reply(reply, reasoning)
            
            if not reply_validation["valid"]:
                return {
                    "success": False,
                    "method": "reply_validation_failed",
                    "reply": reply,
                    "reasoning": reasoning,
                    "reply_validation": reply_validation
                }
            
            # All validations passed!
            return {
                "success": True,
                "method": "llm_with_reasoning_validation",
                "reply": reply,
                "reasoning": reasoning,
                "reasoning_score": validation["score"],
                "reply_score": reply_validation["score"],
                "word_count": reply_validation["word_count"]
            }
            
        except Exception as e:
            logger.error(f"Reasoning validation pipeline failed: {e}", exc_info=True)
            return {
                "success": False,
                "method": "pipeline_error",
                "error": str(e)
            }


def create_reasoning_validator(llm_client=None) -> ReasoningValidator:
    """Factory function to create a reasoning validator instance.
    
    Args:
        llm_client: Optional LLM client (auto-created if not provided)
        
    Returns:
        ReasoningValidator instance
    """
    if llm_client is None:
        try:
            from shared.openai_client import get_openai_client
            llm_client = get_openai_client()
        except Exception as e:
            logger.warning(f"Could not create LLM client: {e}")
            llm_client = None
    
    return ReasoningValidator(llm_client)
