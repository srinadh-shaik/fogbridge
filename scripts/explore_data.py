from config import get_connection, RAW_FILES, check_dataset

check_dataset()

con = get_connection()

con.read_parquet(
    RAW_FILES,
    union_by_name=True
).create_view("railway")

print("\nFIRST 10 RECORDS")

con.sql("""
    SELECT *
    FROM railway
    LIMIT 10
""").show()

print("\nDATASET SCHEMA")

con.sql("""
    DESCRIBE railway
""").show()

print("\nTOTAL RECORDS")

con.sql("""
    SELECT COUNT(*) AS total_rows
    FROM railway
""").show()

print("\nUNIQUE TRAINS")

con.sql("""
    SELECT COUNT(DISTINCT train_number) AS trains
    FROM railway
""").show()

print("\nUNIQUE STATIONS")

con.sql("""
    SELECT COUNT(DISTINCT station_code) AS stations
    FROM railway
""").show()

print("\nJOURNEY STATUS")

con.sql("""
    SELECT
        status,
        COUNT(*) AS stop_rows,
        COUNT(DISTINCT (train_number, start_date))
            AS journeys
    FROM railway
    GROUP BY status
    ORDER BY journeys DESC
""").show()

con.close()

print("\nDataset exploration completed!")
