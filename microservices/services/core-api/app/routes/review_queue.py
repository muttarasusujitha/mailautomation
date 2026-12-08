"""Human Review Queue API Endpoints.

API for managing human review queue to achieve 100% accuracy.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db

router = APIRouter(prefix="/api/v1/admin/review-queue", tags=["review-queue"])


# ============================================
# Request/Response Models
# ============================================

class ReviewItem(BaseModel):
    """Review queue item."""
    id: str
    task_type: str
    task_data: dict
    result: dict
    priority: str
    priority_score: int
    status: str
    confidence: float
    method: str
    reasoning: str
    proposed_action: str
    created_at: datetime
    updated_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    decision: Optional[str] = None
    notes: Optional[str] = None
    executed_at: Optional[datetime] = None
    execution_result: Optional[dict] = None


class ReviewStats(BaseModel):
    """Review queue statistics."""
    pending: int
    approved: int
    rejected: int
    total: int
    avg_confidence: float


class ApproveRequest(BaseModel):
    """Approve review request."""
    reviewed_by: str
    notes: Optional[str] = None


class RejectRequest(BaseModel):
    """Reject review request."""
    reviewed_by: str
    reason: str


class ApproveResponse(BaseModel):
    """Approve review response."""
    success: bool
    execution_result: dict


# ============================================
# API Endpoints
# ============================================

@router.get("/stats", response_model=ReviewStats)
async def get_review_stats(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Get review queue statistics.
    
    Returns queue size, approval rate, and other metrics.
    """
    collection = db.human_review_queue
    
    # Get counts
    pending = await collection.count_documents({"status": "pending"})
    approved = await collection.count_documents({"status": "approved"})
    rejected = await collection.count_documents({"status": "rejected"})
    total = pending + approved + rejected
    
    # Calculate average confidence
    pipeline = [
        {"$group": {
            "_id": None,
            "avg_confidence": {"$avg": "$confidence"}
        }}
    ]
    result = await collection.aggregate(pipeline).to_list(1)
    avg_confidence = result[0]["avg_confidence"] if result else 0.0
    
    return ReviewStats(
        pending=pending,
        approved=approved,
        rejected=rejected,
        total=total,
        avg_confidence=avg_confidence
    )


@router.get("/pending", response_model=List[ReviewItem])
async def get_pending_reviews(
    task_type: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 50,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get pending review items.
    
    Args:
        task_type: Filter by task type (optional)
        priority: Filter by priority (optional)
        limit: Maximum number of items (default 50)
        
    Returns:
        List of pending review items
    """
    from bson import ObjectId
    
    collection = db.human_review_queue
    
    # Build query
    query = {"status": "pending"}
    if task_type:
        query["task_type"] = task_type
    if priority:
        query["priority"] = priority
    
    # Get items sorted by priority and creation time
    cursor = collection.find(query).sort([
        ("priority_score", -1),
        ("created_at", 1)
    ]).limit(limit)
    
    items = await cursor.to_list(length=limit)
    
    # Convert to response model
    review_items = []
    for item in items:
        review_items.append(ReviewItem(
            id=str(item["_id"]),
            task_type=item["task_type"],
            task_data=item["task_data"],
            result=item["result"],
            priority=item["priority"],
            priority_score=item["priority_score"],
            status=item["status"],
            confidence=item["confidence"],
            method=item["method"],
            reasoning=item["reasoning"],
            proposed_action=item.get("proposed_action", ""),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            reviewed_at=item.get("reviewed_at"),
            reviewed_by=item.get("reviewed_by"),
            decision=item.get("decision"),
            notes=item.get("notes"),
            executed_at=item.get("executed_at"),
            execution_result=item.get("execution_result")
        ))
    
    return review_items


@router.get("/{review_id}", response_model=ReviewItem)
async def get_review_item(review_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    """Get a specific review item by ID.
    
    Args:
        review_id: Review queue item ID
        
    Returns:
        Review item details
    """
    from bson import ObjectId
    
    item = await db["human_review_queue"].find_one({"_id": ObjectId(review_id)})
    
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review item {review_id} not found"
        )
    
    return ReviewItem(
        id=str(item["_id"]),
        task_type=item["task_type"],
        task_data=item["task_data"],
        result=item["result"],
        priority=item["priority"],
        priority_score=item["priority_score"],
        status=item["status"],
        confidence=item["confidence"],
        method=item["method"],
        reasoning=item["reasoning"],
        proposed_action=item.get("proposed_action", ""),
        created_at=item["created_at"],
        updated_at=item["updated_at"],
        reviewed_at=item.get("reviewed_at"),
        reviewed_by=item.get("reviewed_by"),
        decision=item.get("decision"),
        notes=item.get("notes"),
        executed_at=item.get("executed_at"),
        execution_result=item.get("execution_result")
    )


@router.post("/{review_id}/approve", response_model=ApproveResponse)
async def approve_review(
    review_id: str,
    request: ApproveRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Approve a review item and execute the task.
    
    Args:
        review_id: Review queue item ID
        request: Approval request with reviewer info
        
    Returns:
        Execution result
    """
    from bson import ObjectId
    
    collection = db.human_review_queue
    
    # Get the item
    item = await collection.find_one({"_id": ObjectId(review_id)})
    
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review item {review_id} not found"
        )
    
    if item["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Item already {item['status']}"
        )
    
    # Update status to approved
    await collection.update_one(
        {"_id": ObjectId(review_id)},
        {
            "$set": {
                "status": "approved",
                "reviewed_by": request.reviewed_by,
                "reviewed_at": datetime.utcnow(),
                "notes": request.notes,
                "updated_at": datetime.utcnow(),
                "decision": "approve"
            }
        }
    )
    
    # Note: The actual execution will be handled by celery-worker polling for approved items
    # or by the email service when it processes approved reviews
    result = {
        "success": True,
        "approved": True,
        "reviewed_by": request.reviewed_by,
        "message": "Item approved and ready for execution"
    }
    
    return ApproveResponse(
        success=True,
        execution_result=result
    )


@router.post("/{review_id}/reject")
async def reject_review(
    review_id: str,
    request: RejectRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Reject a review item.
    
    Args:
        review_id: Review queue item ID
        request: Rejection request with reason
        
    Returns:
        Success confirmation
    """
    from bson import ObjectId
    
    collection = db.human_review_queue
    
    # Get the item
    item = await collection.find_one({"_id": ObjectId(review_id)})
    
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review item {review_id} not found"
        )
    
    if item["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Item already {item['status']}"
        )
    
    # Update status to rejected
    await collection.update_one(
        {"_id": ObjectId(review_id)},
        {
            "$set": {
                "status": "rejected",
                "reviewed_by": request.reviewed_by,
                "reviewed_at": datetime.utcnow(),
                "decision": "reject",
                "notes": request.reason,
                "updated_at": datetime.utcnow()
            }
        }
    )
    
    return {"success": True, "message": "Review rejected"}


@router.get("/history/approved", response_model=List[ReviewItem])
async def get_approved_reviews(
    limit: int = 100,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get approved review history.
    
    Args:
        limit: Maximum number of items (default 100)
        
    Returns:
        List of approved reviews
    """
    items = await db["human_review_queue"].find(
        {"status": "approved"}
    ).sort("reviewed_at", -1).limit(limit).to_list(length=limit)
    
    review_items = []
    for item in items:
        review_items.append(ReviewItem(
            id=str(item["_id"]),
            task_type=item["task_type"],
            task_data=item["task_data"],
            result=item["result"],
            priority=item["priority"],
            priority_score=item["priority_score"],
            status=item["status"],
            confidence=item["confidence"],
            method=item["method"],
            reasoning=item["reasoning"],
            proposed_action=item.get("proposed_action", ""),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            reviewed_at=item.get("reviewed_at"),
            reviewed_by=item.get("reviewed_by"),
            decision=item.get("decision"),
            notes=item.get("notes"),
            executed_at=item.get("executed_at"),
            execution_result=item.get("execution_result")
        ))
    
    return review_items


@router.get("/history/rejected", response_model=List[ReviewItem])
async def get_rejected_reviews(
    limit: int = 100,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get rejected review history.
    
    Args:
        limit: Maximum number of items (default 100)
        
    Returns:
        List of rejected reviews
    """
    items = await db["human_review_queue"].find(
        {"status": "rejected"}
    ).sort("reviewed_at", -1).limit(limit).to_list(length=limit)
    
    review_items = []
    for item in items:
        review_items.append(ReviewItem(
            id=str(item["_id"]),
            task_type=item["task_type"],
            task_data=item["task_data"],
            result=item["result"],
            priority=item["priority"],
            priority_score=item["priority_score"],
            status=item["status"],
            confidence=item["confidence"],
            method=item["method"],
            reasoning=item["reasoning"],
            proposed_action=item.get("proposed_action", ""),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            reviewed_at=item.get("reviewed_at"),
            reviewed_by=item.get("reviewed_by"),
            decision=item.get("decision"),
            notes=item.get("notes"),
            executed_at=item.get("executed_at"),
            execution_result=item.get("execution_result")
        ))
    
    return review_items
