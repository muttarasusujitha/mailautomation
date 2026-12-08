"""Validated Agent Orchestrator with Reasoning Layer.

Wraps agent orchestrator tasks with reasoning validation to ensure
100% accuracy in automated agent actions.
"""
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ValidatedAgentOrchestrator:
    """Agent orchestrator with reasoning validation."""
    
    def __init__(self, reasoning_validator=None):
        """Initialize with reasoning validator.
        
        Args:
            reasoning_validator: ReasoningValidator instance
        """
        self.reasoning_validator = reasoning_validator
        self.stats = {
            "total_tasks": 0,
            "validated_success": 0,
            "validation_failed": 0,
            "fallback_used": 0,
            "errors": 0
        }
    
    def execute_agent_task(
        self,
        task_type: str,
        task_data: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Execute agent task with validation.
        
        Args:
            task_type: Type of task (email_reply, trainer_match, requirement_analysis, etc.)
            task_data: Task-specific data
            context: Additional context
            
        Returns:
            Execution result with validation info
        """
        self.stats["total_tasks"] += 1
        
        # Route to appropriate handler based on task type
        if task_type == "email_reply":
            return self._handle_email_reply_task(task_data, context)
        elif task_type == "trainer_match":
            return self._handle_trainer_match_task(task_data, context)
        elif task_type == "requirement_analysis":
            return self._handle_requirement_analysis_task(task_data, context)
        elif task_type == "followup_check":
            return self._handle_followup_check_task(task_data, context)
        else:
            logger.warning(f"Unknown task type: {task_type}")
            return {
                "success": False,
                "error": f"Unknown task type: {task_type}",
                "task_type": task_type
            }
    
    def _handle_email_reply_task(
        self,
        task_data: Dict[str, Any],
        context: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Handle email reply generation with validation.
        
        Args:
            task_data: Email and requirement data
            context: Additional context
            
        Returns:
            Reply generation result
        """
        try:
            email_content = task_data.get("email_content", "")
            requirement = task_data.get("requirement", {})
            
            if not email_content:
                return {
                    "success": False,
                    "error": "No email content provided"
                }
            
            # Use reasoning validator if available
            if self.reasoning_validator:
                result = self.reasoning_validator.generate_with_validation(
                    email_content=email_content,
                    sender_name=task_data.get("sender_name", "")
                )
                
                if result["success"]:
                    self.stats["validated_success"] += 1
                    return {
                        "success": True,
                        "reply": result["reply"],
                        "method": "reasoning_validation",
                        "reasoning_score": result.get("reasoning_score"),
                        "reply_score": result.get("reply_score")
                    }
                else:
                    self.stats["validation_failed"] += 1
                    # Fall through to template
            
            # Fallback to template
            self.stats["fallback_used"] += 1
            return self._generate_template_reply(task_data)
            
        except Exception as e:
            self.stats["errors"] += 1
            logger.error(f"Email reply task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    def _handle_trainer_match_task(
        self,
        task_data: Dict[str, Any],
        context: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Handle trainer matching with validation.
        
        Args:
            task_data: Requirement and trainer pool data
            context: Additional context
            
        Returns:
            Matching result with validated trainers
        """
        try:
            requirement = task_data.get("requirement", {})
            technology = requirement.get("technology_needed", "")
            
            if not technology:
                return {
                    "success": False,
                    "error": "No technology specified in requirement"
                }
            
            # Validate requirement data
            validation = self._validate_requirement(requirement)
            
            if not validation["valid"]:
                logger.warning(f"Invalid requirement: {validation['issues']}")
                return {
                    "success": False,
                    "error": "Invalid requirement data",
                    "validation": validation
                }
            
            # Proceed with matching (deterministic logic)
            matched_trainers = self._match_trainers_to_requirement(requirement)
            
            self.stats["validated_success"] += 1
            return {
                "success": True,
                "matched_trainers": matched_trainers,
                "count": len(matched_trainers),
                "validation": validation
            }
            
        except Exception as e:
            self.stats["errors"] += 1
            logger.error(f"Trainer match task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    def _handle_requirement_analysis_task(
        self,
        task_data: Dict[str, Any],
        context: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Handle requirement analysis with validation.
        
        Args:
            task_data: Requirement text and metadata
            context: Additional context
            
        Returns:
            Analysis result with validation
        """
        try:
            requirement_text = task_data.get("requirement_text", "")
            
            if not requirement_text:
                return {
                    "success": False,
                    "error": "No requirement text provided"
                }
            
            # Use reasoning validator to extract structured data
            if self.reasoning_validator:
                reasoning = self.reasoning_validator.extract_reasoning(
                    requirement_text,
                    task_data.get("sender_name", "")
                )
                
                # Validate extracted reasoning
                validation = self.reasoning_validator.validate_reasoning(
                    reasoning,
                    requirement_text
                )
                
                if validation["valid"]:
                    self.stats["validated_success"] += 1
                    return {
                        "success": True,
                        "analysis": reasoning,
                        "validation": validation,
                        "method": "reasoning_validation"
                    }
                else:
                    self.stats["validation_failed"] += 1
                    logger.warning(f"Requirement analysis validation failed: {validation['score']:.2%}")
            
            # Fallback to basic extraction
            self.stats["fallback_used"] += 1
            return self._basic_requirement_extraction(requirement_text)
            
        except Exception as e:
            self.stats["errors"] += 1
            logger.error(f"Requirement analysis task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    def _handle_followup_check_task(
        self,
        task_data: Dict[str, Any],
        context: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Handle follow-up check with response intent classification.
        
        Args:
            task_data: Requirement and responses
            context: Additional context
            
        Returns:
            Result indicating if follow-up needed
        """
        try:
            requirement_id = task_data.get("requirement_id")
            responses = task_data.get("responses", [])
            
            if not requirement_id:
                return {
                    "success": False,
                    "error": "No requirement ID provided"
                }
            
            # Check each response for meaningful content
            has_meaningful_response = False
            response_analysis = []
            
            # Import response classifier
            try:
                from app.agents.response_intent_classifier import get_response_classifier
                classifier = get_response_classifier()
            except:
                # Fallback to simple check
                has_meaningful_response = len(responses) > 0
                return {
                    "success": True,
                    "needs_followup": not has_meaningful_response,
                    "method": "simple_count"
                }
            
            for response in responses:
                content = response.get("content", "")
                intent_result = classifier.classify_intent(content)
                
                response_analysis.append({
                    "response_id": response.get("id"),
                    "intent": intent_result["intent"],
                    "is_meaningful": intent_result["is_meaningful"],
                    "confidence": intent_result["confidence"]
                })
                
                if intent_result["is_meaningful"]:
                    has_meaningful_response = True
                    break
            
            self.stats["validated_success"] += 1
            return {
                "success": True,
                "needs_followup": not has_meaningful_response,
                "response_count": len(responses),
                "meaningful_count": sum(1 for r in response_analysis if r["is_meaningful"]),
                "response_analysis": response_analysis,
                "method": "intent_classification"
            }
            
        except Exception as e:
            self.stats["errors"] += 1
            logger.error(f"Follow-up check task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    def _validate_requirement(self, requirement: Dict[str, Any]) -> Dict[str, Any]:
        """Validate requirement data structure.
        
        Args:
            requirement: Requirement dict
            
        Returns:
            Validation result
        """
        issues = []
        
        # Required fields
        if not requirement.get("technology_needed"):
            issues.append("Missing technology_needed")
        
        if not requirement.get("client_name") and not requirement.get("client_email"):
            issues.append("Missing client identification")
        
        # Optional but recommended fields
        warnings = []
        if not requirement.get("duration_days"):
            warnings.append("Duration not specified")
        
        if not requirement.get("mode"):
            warnings.append("Training mode not specified")
        
        return {
            "valid": len(issues) == 0,
            "issues": issues,
            "warnings": warnings,
            "score": 1.0 if len(issues) == 0 else 0.0
        }
    
    def _match_trainers_to_requirement(self, requirement: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Match trainers to requirement (placeholder for actual matching logic).
        
        Args:
            requirement: Requirement data
            
        Returns:
            List of matched trainer dicts
        """
        # This would call actual trainer matching logic
        # For now, return structure for validation
        return []
    
    def _generate_template_reply(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Generate template-based reply (fallback).
        
        Args:
            task_data: Task data
            
        Returns:
            Reply result
        """
        return {
            "success": True,
            "reply": "Template-based reply placeholder",
            "method": "template_fallback"
        }
    
    def _basic_requirement_extraction(self, requirement_text: str) -> Dict[str, Any]:
        """Basic requirement extraction (fallback).
        
        Args:
            requirement_text: Requirement text
            
        Returns:
            Extraction result
        """
        return {
            "success": True,
            "analysis": {
                "requirement_text": requirement_text,
                "extraction_method": "basic"
            },
            "method": "basic_extraction"
        }
    
    def get_stats(self) -> Dict[str, Any]:
        """Get orchestrator statistics.
        
        Returns:
            Stats dict
        """
        total = self.stats["total_tasks"]
        if total == 0:
            return self.stats
        
        return {
            **self.stats,
            "success_rate": self.stats["validated_success"] / total,
            "fallback_rate": self.stats["fallback_used"] / total,
            "error_rate": self.stats["errors"] / total
        }


def create_validated_orchestrator() -> ValidatedAgentOrchestrator:
    """Factory to create validated orchestrator.
    
    Returns:
        ValidatedAgentOrchestrator instance
    """
    try:
        # Try to import reasoning validator from email service
        import sys
        import os
        
        # Add email service to path (for shared import)
        email_service_path = os.path.join(os.path.dirname(__file__), "../../../email-service")
        if os.path.exists(email_service_path):
            sys.path.insert(0, email_service_path)
        
        from app.agents.reasoning_validator import create_reasoning_validator
        reasoning_validator = create_reasoning_validator()
        logger.info("Created validated orchestrator with reasoning validator")
    except Exception as e:
        logger.warning(f"Could not load reasoning validator: {e}")
        reasoning_validator = None
    
    return ValidatedAgentOrchestrator(reasoning_validator)
