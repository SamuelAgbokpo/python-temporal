import psycopg2
from dotenv import load_dotenv
import os

load_dotenv()

# Database Configuration
WALLET_DB_HOST = os.getenv("WALLET_DB_HOST")
WALLET_DB_USER = os.getenv("WALLET_DB_USER")
WALLET_DB_PASS = os.getenv("WALLET_DB_PASS")
WALLET_DB_NAME = os.getenv("WALLET_DB_NAME")
WALLET_DB_PORT = os.getenv("WALLET_DB_PORT", "5432")

try:
    # Connect to PostgreSQL
    conn = psycopg2.connect(
        host=WALLET_DB_HOST,
        user=WALLET_DB_USER,
        password=WALLET_DB_PASS,
        dbname=WALLET_DB_NAME,
        port=WALLET_DB_PORT
    )
    
    cur = conn.cursor()
    
    # Check what columns exist in the wallet table
    cur.execute("""
        SELECT column_name, data_type 
        FROM information_schema.columns 
        WHERE table_name = 'wallet'
        ORDER BY ordinal_position;
    """)
    
    print("=" * 60)
    print("WALLET TABLE SCHEMA:")
    print("=" * 60)
    columns = cur.fetchall()
    for column_name, data_type in columns:
        print(f"{column_name:<30} {data_type}")
    
    print("\n" + "=" * 60)
    print("SAMPLE DATA FROM WALLET TABLE (id = 506):")
    print("=" * 60)
    
    # Get sample data for wallet id 100 (id is integer)
    cur.execute("SELECT * FROM wallet WHERE id = 506 LIMIT 1;")
    sample = cur.fetchone()
    
    if sample:
        # Get column names
        col_names = [desc[0] for desc in cur.description]
        print("\nColumn names:", col_names)
        print("\nSample data:")
        for col_name, value in zip(col_names, sample):
            print(f"{col_name:<30} {value}")
    else:
        print("No data found for id = 506")
    
    cur.close()
    conn.close()
    
except Exception as e:
    print(f"Error: {e}")