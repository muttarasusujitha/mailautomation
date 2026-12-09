#!/usr/bin/env python3
"""Test stats calculation."""
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def test():
    client = AsyncIOMotorClient('mongodb://mongo:27017')
    db = client.mailautomation
    collection = db.human_review_queue
    
    # Test counts
    pending = await collection.count_documents({"status": "pending"})
    approved = await collection.count_documents({"status": "approved"})
    rejected = await collection.count_documents({"status": "rejected"})
    
    print(f'Pending: {pending}')
    print(f'Approved: {approved}')
    print(f'Rejected: {rejected}')
    print(f'Total: {pending + approved + rejected}')
    
    # Test aggregation
    pipeline = [
        {"$group": {
            "_id": None,
            "avg_confidence": {"$avg": "$confidence"}
        }}
    ]
    result = await collection.aggregate(pipeline).to_list(1)
    print(f'Aggregation result: {result}')
    
    if result:
        avg_confidence = result[0]["avg_confidence"]
        print(f'Average confidence: {avg_confidence}')
    else:
        print('No aggregation result')

if __name__ == "__main__":
    asyncio.run(test())
