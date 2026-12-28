-- synthetic staff, rules, cutover state and audit anchor; no real people or patients
INSERT INTO staff (id, role, active) VALUES
('tech-1','technologist',true),
('tech-2','technologist',true),
('nurse-1','nurse',true),
('dr-1','physician',true),
('dr-2','physician',false),
('sys','system',true)
ON CONFLICT (id) DO NOTHING;
-- @@
INSERT INTO critical_rules (test_code, scope, unit, low, high, ack_timeout_sec, escalate_to) VALUES
('CRP','adult','mg/L',NULL,50,300,'dr-1'),
('K','adult','mmol/L',2.5,6.5,300,'dr-1'),
('K','pediatric','mmol/L',3.0,6.0,180,'dr-1'),
('GLU','adult','mmol/L',2.2,22.0,300,'dr-1'),
('GLU','adult','mg/dL',40,400,300,'dr-1')
ON CONFLICT (test_code, scope, unit) DO NOTHING;
-- @@
INSERT INTO cutover_state (id, state, legacy_read_only, new_read_only, changed_at)
VALUES (1,'shadow',false,false, now())
ON CONFLICT (id) DO NOTHING;
-- @@
INSERT INTO audit_head (id, seq, hash) VALUES (1, 0, repeat('0',64))
ON CONFLICT (id) DO NOTHING;
