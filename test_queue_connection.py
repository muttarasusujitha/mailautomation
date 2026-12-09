#!/usr/bin/env python3
"""Test review queue connection."""
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def test():
    client = AsyncIOMotorClient('mongodb://mongo:27017')
    db = client.mailautomation
    
    # Count total items
    total = await db.human_review_queue.count_documents({})
    print(f'Total items: {total}')
    
    # Count pending
    pending = await db.human_review_queue.count_documents({"status": "pending"})
    print(f'Pending items: {pending}')
    
    # Get first item
    item = await db.human_review_queue.find_one({})
    if item:
        print(f'First item ID: {item["_id"]}')
        print(f'Status: {item.get("status")}')
        print(f'Confidence: {item.get("confidence")}')

if __name__ == "__main__":
    asyncio.run(test())
