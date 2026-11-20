-- Schema only. Private rosters and attendance are imported by explicit CLI setup.
-- All tables are namespaced. Existing JMS employee and audit tables are untouched.

CREATE TABLE IF NOT EXISTS attendance_people (
    id VARCHAR(64) NOT NULL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    department VARCHAR(200) NOT NULL,
    source_sheet VARCHAR(200) NOT NULL,
    source_row BIGINT UNSIGNED NOT NULL,
    is_active TINYINT UNSIGNED NOT NULL DEFAULT 1,
    CONSTRAINT chk_att_people_active CHECK (is_active IN (0,1)),
    CONSTRAINT chk_att_people_source_row CHECK (source_row > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS attendance_roster_revisions (
    version BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    applied_at VARCHAR(50) NOT NULL,
    source_filename VARCHAR(255) NOT NULL,
    active_count BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS attendance_days (
    date DATE NOT NULL PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL DEFAULT 0,
    updated_at VARCHAR(50) NULL,
    write_token VARCHAR(512) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS attendance_records (
    date DATE NOT NULL,
    person_id VARCHAR(64) NOT NULL,
    status VARCHAR(7) NOT NULL,
    overtime_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    short_leave_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    notes VARCHAR(300) NOT NULL DEFAULT '',
    updated_at VARCHAR(50) NOT NULL,
    PRIMARY KEY(date,person_id),
    KEY idx_att_records_person_date(person_id,date),
    CONSTRAINT fk_att_records_day FOREIGN KEY(date) REFERENCES attendance_days(date),
    CONSTRAINT fk_att_records_person FOREIGN KEY(person_id) REFERENCES attendance_people(id),
    CONSTRAINT chk_att_records_status CHECK (status IN ('present','absent')),
    CONSTRAINT chk_att_records_ot CHECK (overtime_minutes IN (0,30,45,60,90,120,180,240,300,360)),
    CONSTRAINT chk_att_records_sl CHECK (short_leave_minutes IN (0,30,45,60,90,120,180,240,300,360)),
    CONSTRAINT chk_att_records_absent CHECK (status='present' OR (overtime_minutes=0 AND short_leave_minutes=0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS attendance_audit (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    date DATE NOT NULL,
    person_id VARCHAR(64) NOT NULL,
    previous_json LONGTEXT NULL,
    current_json LONGTEXT NULL,
    changed_at VARCHAR(50) NOT NULL,
    actor VARCHAR(200) NOT NULL,
    actor_user_id BIGINT UNSIGNED NULL,
    KEY idx_att_audit_date_id(date,id),
    CONSTRAINT fk_att_audit_person FOREIGN KEY(person_id) REFERENCES attendance_people(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
