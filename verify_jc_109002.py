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

print('=== JOB CARD 109002 ===')
cursor.execute('SELECT * FROM job_cards WHERE job_card_no = %s', ('109002',))
for row in cursor.fetchall():
    print('job_cards:', row)

cursor.execute('SELECT * FROM job_card_items WHERE job_card_no = %s', ('109002',))
for row in cursor.fetchall():
    print('job_card_items:', row)

cursor.execute('SELECT * FROM job_card_process_days WHERE job_card_no = %s', ('109002',))
print('job_card_process_days:')
for row in cursor.fetchall():
    print(' ', row)

cursor.close()
conn.close()
