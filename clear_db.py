import asyncio
import asyncpg
import os
import sys
from dotenv import load_dotenv

load_dotenv()

async def clear_database(workspace_id: int):
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("Error: DATABASE_URL not found in environment.")
        return

    print(f"Connecting to database...")
    conn = await asyncpg.connect(db_url)
    
    tables = [
        "products",
        "products_raw",
        "pipeline_products",
        "jobs",
        "post_log"
    ]
    
    try:
        for table in tables:
            print(f"Clearing table: {table}...")
            await conn.execute(f"DELETE FROM {table} WHERE workspace_id=$1", workspace_id)
        
        print(f"\nSuccess! All product data, jobs and logs of workspace {workspace_id} have been erased.")
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        await conn.close()

if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("Usage: python clear_db.py WORKSPACE_ID")
    asyncio.run(clear_database(int(sys.argv[1])))
