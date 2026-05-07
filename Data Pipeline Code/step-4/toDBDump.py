import pandas as pd
import math
import os

def escape_sql(value):
    """Escape values safely for SQL."""
    if pd.isna(value) or value == "":
        return "NULL"
    value = str(value)
    value = value.replace("\\", "\\\\")
    value = value.replace("'", "\\'")
    return f"'{value}'"

def generate_sql_dumps(csv_file, output_dir="sql_dumps_gadarpur", parts=5, table_name="voter_details"):
    df = pd.read_csv(csv_file, dtype=str).fillna("")

    os.makedirs(output_dir, exist_ok=True)

    total_rows = len(df)
    chunk_size = math.ceil(total_rows / parts)

    print(f"Total rows: {total_rows}")
    print(f"Rows per part: ~{chunk_size}")

    columns = df.columns.tolist()
    column_str = ", ".join([f"`{col}`" for col in columns])

    for i in range(parts):
        start = i * chunk_size
        end = min((i + 1) * chunk_size, total_rows)

        chunk = df.iloc[start:end]

        file_path = os.path.join(output_dir, f"dump_part_{i+1}.sql")

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(f"-- Dump Part {i+1}\n")
            f.write(f"-- Rows {start} to {end}\n\n")

            # Optional: Disable checks for faster import
            f.write("SET autocommit=0;\n")
            f.write("SET unique_checks=0;\n")
            f.write("SET foreign_key_checks=0;\n\n")

            values_list = []

            for _, row in chunk.iterrows():
                values = [escape_sql(row[col]) for col in columns]
                values_str = "(" + ", ".join(values) + ")"
                values_list.append(values_str)

            # Batch insert
            insert_query = f"INSERT INTO `{table_name}` ({column_str}) VALUES\n"
            insert_query += ",\n".join(values_list) + ";\n"

            f.write(insert_query)

            # Commit
            f.write("\nCOMMIT;\n")

        print(f"✅ Created: {file_path}")


# -------------------------------
# Usage
# -------------------------------
if __name__ == "__main__":
    generate_sql_dumps("final_voter_gadarpur.csv", parts=8)