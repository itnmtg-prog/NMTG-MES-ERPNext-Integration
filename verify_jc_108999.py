import mysql.connector

conn = mysql.connector.connect(
    host='127.0.0.1',
    port=3306,
    database='jms_demo2',
    user='root',
    password='admin@123',
    auth_plugin='mysql_native_password'
)

cursor = conn.cursor(dictionary=True)

# Check job_cards table
print('=== JOB CARDS ===')
cursor.execute('SELECT * FROM job_cards WHERE job_card_no = %s', ('108999',))
for row in cursor.fetchall():
    print(row)

# Check job_card_items table
print('\n=== JOB CARD ITEMS ===')
cursor.execute('SELECT * FROM job_card_items WHERE job_card_no = %s', ('108999',))
for row in cursor.fetchall():
    print(row)

# Check job_card_process_days table
print('\n=== PROCESS DAYS ===')
cursor.execute('SELECT * FROM job_card_process_days WHERE job_card_no = %s', ('108999',))
for row in cursor.fetchall():
    print(row)

cursor.close()
conn.close()
