#!/usr/bin/env python3
"""Test endpoint directly."""
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

# Copy the stats endpoint logic
async def get_review_stats():
    # Simulate get_db dependency
    client = AsyncIOMotorClient('mongodb://mongo:27017')
    db = client.mailautomation
    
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
    
    return {
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "total": total,
        "avg_confidence": avg_confidence
    }

if __name__ == "__main__":
    result = asyncio.run(get_review_stats())
    print(result)
