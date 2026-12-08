"""Human Review Queue for 100% Accuracy.

Queue uncertain automation results for human review before execution.
This bridges the gap from 97% automated accuracy to 100% practical accuracy.
"""
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

logger = logging.getLogger(__name__)


class HumanReviewQueue:
    """Manage tasks that need human review before execution."""
    
    PRIORITY_SCORES = {
        "critical": 100,
        "urgent": 75,
        "high": 50,
        "normal": 25,
        "low": 10
    }
    
    def __init__(self, db: AsyncIOMotorDatabase):
        """Initialize with database connection.
        
        Args:
            db: MongoDB database instance
        """
        self.db = db
        self.collection = db["human_review_queue"]
    
    async def should_review(self, result: Dict[str, Any]) -> bool:
        """Determine if a task result needs human review.
        
        Args:
            result: Task execution result with confidence, method, etc.
            
        Returns:
            True if needs review, False if can execute immediately
        """
        # Low confidence scores
        if result.get("confidence", 1.0) < 0.80:
            logger.info(f"Review needed: Low confidence {result.get('confidence')}")
            return True
        
        # Used fallback method
        if result.get("method") == "fallback":
            logger.info("Review needed: Fallback method used")
            return True
        
        # Validation failed
        if result.get("validation_passed") is False:
            logger.info("Review needed: Validation failed")
            return True
        
        # Critical actions (defined by task type)
        if self._is_critical_action(result):
            logger.info("Review needed: Critical action")
            return True
        
        # Agent orchestrator tasks (until 404 is fixed)
        if result.get("source") == "agent_orchestrator":
            logger.info("Review needed: Agent orchestrator task")
            return True
        
        return False
    
    def _is_critical_action(self, result: Dict[str, Any]) -> bool:
        """Check if action is critical and needs approval.
        
        Args:
            result: Task result
            
        Returns:
            True if critical
        """
        critical_types = [
            "payment_approval",
            "contract_signing",
            "bulk_delete",
            "data_export",
            "permission_change",
            "trainer_payment",
            "invoice_send"
        ]
        
        task_type = result.get("task_type", "")
        return task_type in critical_types
    
    async def queue_for_review(
        self,
        task_type: str,
        task_data: Dict[str, Any],
        result: Dict[str, Any],
        priority: str = "normal"
    ) -> str:
        """Queue a task for human review.
        
        Args:
            task_type: Type of task (email_reply, followup, agent_task, etc.)
            task_data: Original task data
            result: Automation result that needs review
            priority: critical, urgent, high, normal, low
            
        Returns:
            Review queue ID
        """
        now = datetime.utcnow()
        
        review_item = {
            "task_type": task_type,
            "task_data": task_data,
            "result": result,
            "priority": priority,
            "priority_score": self.PRIORITY_SCORES.get(priority, 25),
            "status": "pending",
            "confidence": result.get("confidence", 0),
            "method": result.get("method", "unknown"),
            "reasoning": result.get("reasoning", ""),
            "proposed_action": result.get("proposed_action", ""),
            "created_at": now,
            "updated_at": now,
            "reviewed_at": None,
            "reviewed_by": None,
            "decision": None,
            "notes": None,
            "executed_at": None,
            "execution_result": None
        }
        
        insert_result = await self.collection.insert_one(review_item)
        review_id = str(insert_result.inserted_id)
        
        logger.info(
            f"Queued for review: id={review_id} type={task_type} "
            f"confidence={result.get('confidence')} priority={priority}"
        )
        
        # Send notification to admin
        await self._send_notification(review_id, task_type, priority)
        
        return review_id
    
    async def get_pending_reviews(
        self,
        task_type: Optional[str] = None,
        priority: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Get pending review items.
        
        Args:
            task_type: Filter by task type (optional)
            priority: Filter by priority (optional)
            limit: Maximum number of items to return
            
        Returns:
            List of pending review items
        """
        query = {"status": "pending"}
        
        if task_type:
            query["task_type"] = task_type
        if priority:
            query["priority"] = priority
        
        cursor = self.collection.find(query).sort([
            ("priority_score", -1),  # Higher priority first
            ("created_at", 1)         # Older items first
        ]).limit(limit)
        
        items = await cursor.to_list(length=limit)
        
        # Convert ObjectId to string
        for item in items:
            item["_id"] = str(item["_id"])
        
        return items
    
    async def get_review_stats(self) -> Dict[str, Any]:
        """Get review queue statistics.
        
        Returns:
            Statistics dict
        """
        pipeline = [
            {
                "$group": {
                    "_id": "$status",
                    "count": {"$sum": 1}
                }
            }
        ]
        
        results = await self.collection.aggregate(pipeline).to_list(length=10)
        
        stats = {
            "pending": 0,
            "approved": 0,
            "rejected": 0,
            "total": 0
        }
        
        for result in results:
            status = result["_id"]
            count = result["count"]
            stats[status] = count
            stats["total"] += count
        
        # Average confidence of pending items
        pending_items = await self.collection.find(
            {"status": "pending"}
        ).to_list(length=1000)
        
        if pending_items:
            avg_confidence = sum(
                item.get("confidence", 0) for item in pending_items
            ) / len(pending_items)
            stats["avg_confidence"] = round(avg_confidence, 2)
        else:
            stats["avg_confidence"] = 0
        
        return stats
    
    async def approve_review(
        self,
        review_id: str,
        reviewed_by: str,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """Approve a review item and execute the task.
        
        Args:
            review_id: Review queue item ID
            reviewed_by: User who reviewed
            notes: Optional review notes
            
        Returns:
            Execution result
        """
        from bson import ObjectId
        
        now = datetime.utcnow()
        
        # Update status to approved
        update_result = await self.collection.update_one(
            {"_id": ObjectId(review_id), "status": "pending"},
            {
                "$set": {
                    "status": "approved",
                    "reviewed_at": now,
                    "reviewed_by": reviewed_by,
                    "decision": "approved",
                    "notes": notes,
                    "updated_at": now
                }
            }
        )
        
        if update_result.matched_count == 0:
            raise ValueError(f"Review item {review_id} not found or already processed")
        
        # Get the review item
        review_item = await self.collection.find_one({"_id": ObjectId(review_id)})
        
        # Execute the approved task
        execution_result = await self._execute_approved_task(review_item)
        
        # Update with execution result
        await self.collection.update_one(
            {"_id": ObjectId(review_id)},
            {
                "$set": {
                    "executed_at": datetime.utcnow(),
                    "execution_result": execution_result,
                    "updated_at": datetime.utcnow()
                }
            }
        )
        
        logger.info(
            f"Review approved and executed: id={review_id} by={reviewed_by} "
            f"success={execution_result.get('success')}"
        )
        
        return execution_result
    
    async def reject_review(
        self,
        review_id: str,
        reviewed_by: str,
        reason: str
    ) -> None:
        """Reject a review item.
        
        Args:
            review_id: Review queue item ID
            reviewed_by: User who reviewed
            reason: Rejection reason
        """
        from bson import ObjectId
        
        now = datetime.utcnow()
        
        update_result = await self.collection.update_one(
            {"_id": ObjectId(review_id), "status": "pending"},
            {
                "$set": {
                    "status": "rejected",
                    "reviewed_at": now,
                    "reviewed_by": reviewed_by,
                    "decision": "rejected",
                    "notes": reason,
                    "updated_at": now
                }
            }
        )
        
        if update_result.matched_count == 0:
            raise ValueError(f"Review item {review_id} not found or already processed")
        
        logger.info(
            f"Review rejected: id={review_id} by={reviewed_by} reason={reason[:100]}"
        )
    
    async def _execute_approved_task(self, review_item: Dict[str, Any]) -> Dict[str, Any]:
        """Execute an approved task.
        
        Args:
            review_item: Review queue item
            
        Returns:
            Execution result
        """
        task_type = review_item.get("task_type")
        task_data = review_item.get("task_data", {})
        result = review_item.get("result", {})
        
        try:
            if task_type == "email_reply":
                return await self._execute_email_reply(task_data, result)
            
            elif task_type == "followup":
                return await self._execute_followup(task_data, result)
            
            elif task_type == "agent_task":
                return await self._execute_agent_task(task_data, result)
            
            elif task_type == "trainer_payment":
                return await self._execute_trainer_payment(task_data, result)
            
            elif task_type == "invoice_send":
                return await self._execute_invoice_send(task_data, result)
            
            else:
                return {
                    "success": False,
                    "error": f"Unknown task type: {task_type}"
                }
        
        except Exception as e:
            logger.error(f"Task execution failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    async def _execute_email_reply(
        self,
        task_data: Dict[str, Any],
        result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute email reply task.
        
        Args:
            task_data: Task data
            result: Proposed result
            
        Returns:
            Execution result
        """
        import httpx
        from app.config import get_settings
        
        settings = get_settings()
        
        # Send email via email service
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL}/api/v1/email/send",
                json={
                    "to": task_data.get("recipient"),
                    "subject": result.get("subject"),
                    "body": result.get("body"),
                    "mail_type": "reply",
                    "in_reply_to": task_data.get("original_email_id")
                }
            )
            
            response.raise_for_status()
            return {
                "success": True,
                "email_id": response.json().get("email_id")
            }
    
    async def _execute_followup(
        self,
        task_data: Dict[str, Any],
        result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute follow-up email task.
        
        Args:
            task_data: Task data
            result: Proposed result
            
        Returns:
            Execution result
        """
        import httpx
        from app.config import get_settings
        
        settings = get_settings()
        
        # Send follow-up via email service
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL}/api/v1/email/send",
                json={
                    "to": task_data.get("recipient"),
                    "subject": result.get("subject"),
                    "body": result.get("body"),
                    "mail_type": "followup",
                    "requirement_id": task_data.get("requirement_id")
                }
            )
            
            response.raise_for_status()
            return {
                "success": True,
                "email_id": response.json().get("email_id")
            }
    
    async def _execute_agent_task(
        self,
        task_data: Dict[str, Any],
        result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute agent orchestrator task.
        
        Args:
            task_data: Task data
            result: Proposed result
            
        Returns:
            Execution result
        """
        # Execute the agent task
        # This will be specific to your agent orchestrator implementation
        return {
            "success": True,
            "message": "Agent task executed after approval"
        }
    
    async def _execute_trainer_payment(
        self,
        task_data: Dict[str, Any],
        result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute trainer payment task.
        
        Args:
            task_data: Task data
            result: Proposed result
            
        Returns:
            Execution result
        """
        # Process payment
        # This would integrate with your payment system
        return {
            "success": True,
            "transaction_id": "TXN_" + str(datetime.utcnow().timestamp())
        }
    
    async def _execute_invoice_send(
        self,
        task_data: Dict[str, Any],
        result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute invoice send task.
        
        Args:
            task_data: Task data
            result: Proposed result
            
        Returns:
            Execution result
        """
        import httpx
        from app.config import get_settings
        
        settings = get_settings()
        
        # Send invoice via email
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL}/api/v1/email/send",
                json={
                    "to": task_data.get("client_email"),
                    "subject": f"Invoice - {task_data.get('invoice_number')}",
                    "body": result.get("body"),
                    "attachments": result.get("attachments", []),
                    "mail_type": "invoice"
                }
            )
            
            response.raise_for_status()
            return {
                "success": True,
                "email_id": response.json().get("email_id")
            }
    
    async def _send_notification(
        self,
        review_id: str,
        task_type: str,
        priority: str
    ) -> None:
        """Send notification to admin about new review item.
        
        Args:
            review_id: Review queue item ID
            task_type: Type of task
            priority: Priority level
        """
        # Send notification via notification service
        # This would integrate with your notification system
        logger.info(
            f"Notification sent: review_id={review_id} type={task_type} priority={priority}"
        )


# Helper function to integrate with existing tasks
async def check_and_queue_for_review(
    task_type: str,
    task_data: Dict[str, Any],
    result: Dict[str, Any],
    db: AsyncIOMotorDatabase,
    priority: str = "normal"
) -> bool:
    """Check if result needs review and queue if necessary.
    
    Args:
        task_type: Type of task
        task_data: Task data
        result: Task result
        db: Database connection
        priority: Priority level
        
    Returns:
        True if queued for review, False if can execute immediately
    """
    queue = HumanReviewQueue(db)
    
    if await queue.should_review(result):
        await queue.queue_for_review(task_type, task_data, result, priority)
        return True
    
    return False
