from datetime import date


def seed(sql, case):
    base = 810000 + case * 100
    item, other = base, base + 1
    wo = f'W{item:09d}'
    fg = f'SO-XFER-FG-{case}'
    today = date.today().isoformat()
    customers = [f'Transfer Source {case}', f'Transfer Destination {case}']
    sql("INSERT INTO items (item_code,item_description,size) VALUES (%s,'Locking Assembly MODEL:NMTG','20x50')",(fg,))
    for member in (item,other):
        card = f'TRANSFER-{member}'
        sql("""INSERT INTO job_cards (job_card_no,work_order_no,parent_code,child_code,assembly_name)
               VALUES (%s,%s,%s,'TEST-PART','Locking Assembly QA')""",(card,f'W{member:09d}',fg))
        sql("INSERT INTO job_card_items (id,job_card_no,item_name,job_card_qty,delivery_date) VALUES (%s,%s,'Fixture',80,%s)",
            (member,card,today))
    sql("INSERT INTO dispatch_so_source_batches (id,original_name,uploaded_by) VALUES (%s,'transfer-fixture.xlsx','Fixture')",(base,))
    result = dict(item=item,other=other,wo=wo,fg=fg,base=base)
    for index,name,customer,code,original,due in (
        (1,'source',customers[0],fg,100,75),(2,'destination',customers[1],fg,60,38),
        (3,'same',customers[0],fg,70,55),(4,'wrong',customers[1],'OTHER-FG',20,20),
    ):
        line = base + index
        number = f'S{line}'
        result[name] = dict(line=line,so=number,customer=customer,original=original)
        sql("""INSERT INTO dispatch_so_source_lines
               (id,batch_id,source_row,so_no,so_date,customer_name,due_qty,delivery_date,unit_rate,item_code,
                family_key,model_key,size_key,model_description,size_description)
               VALUES (%s,%s,%s,%s,'2026-11-20',%s,%s,%s,4.1250,%s,'','','','','')""",
            (line,base,index,number,customer,due,today,code))
        sql("""INSERT INTO job_cards (job_card_no,so_no,customer_name,work_order_no,parent_code,so_report_qty,so_date,so_date_csv_verified)
               VALUES (%s,%s,%s,%s,%s,%s,'2026-11-20',1)""",(f'SO-REPORT-{line}',number,customer,wo,code,original))
    for index,line,qty,member,label in ((1,'source',40,item,'source_id'),(2,'destination',10,item,'destination_id'),
                                         (3,'destination',8,other,'other_id')):
        origin=result[line]
        allocation=base+50+index
        result[label]=allocation
        sql("""INSERT INTO dispatch_wo_so_allocations
                (id,fg_item_id,source_line_id,so_no,customer_name,qty,delivery_date,unit_rate,assigned_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s,4.1250,'Fixture')""",(allocation,member,origin['line'],origin['so'],origin['customer'],qty,today))
        sql("INSERT INTO dispatch_so_source_allocations (allocation_id,source_line_id,qty) VALUES (%s,%s,%s)",
            (allocation,origin['line'],qty))
    return result
