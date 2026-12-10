-- Synthetic demonstration records only. Run after schema.sql OR after Alembic migrations.
-- Re-runnable: each row is inserted only if its stable demonstration ID is absent.
SET NOCOUNT ON;

IF NOT EXISTS (SELECT 1 FROM dbo.customers WHERE customer_id = '10000000-0000-4000-8000-000000000001')
  INSERT dbo.customers(customer_id, first_name, last_name, email, phone, communication_preferences)
  VALUES ('10000000-0000-4000-8000-000000000001', 'Aarav', 'Mehta', 'aarav.mehta@example.test', '+91-9000000001', 'email,sms');
IF NOT EXISTS (SELECT 1 FROM dbo.customers WHERE customer_id = '10000000-0000-4000-8000-000000000002')
  INSERT dbo.customers(customer_id, first_name, last_name, email, phone, communication_preferences)
  VALUES ('10000000-0000-4000-8000-000000000002', 'Mira', 'Iyer', 'mira.iyer@example.test', '+91-9000000002', 'email');
IF NOT EXISTS (SELECT 1 FROM dbo.customers WHERE customer_id = '10000000-0000-4000-8000-000000000003')
  INSERT dbo.customers(customer_id, first_name, last_name, email, phone, communication_preferences)
  VALUES ('10000000-0000-4000-8000-000000000003', 'Kabir', 'Rao', 'kabir.rao@example.test', '+91-9000000003', 'sms');

IF NOT EXISTS (SELECT 1 FROM dbo.policies WHERE policy_id = '20000000-0000-4000-8000-000000000001')
  INSERT dbo.policies(policy_id, policy_number, customer_id, policy_type, coverage_amount, premium_amount, start_date, expiry_date, policy_status, auto_renew_enabled)
  VALUES ('20000000-0000-4000-8000-000000000001', 'RF-HL-2026-0001', '10000000-0000-4000-8000-000000000001', 'HEALTH', 2500000, 28400, '2026-12-20', '2027-12-19', 'ACTIVE', 0);
IF NOT EXISTS (SELECT 1 FROM dbo.policies WHERE policy_id = '20000000-0000-4000-8000-000000000002')
  INSERT dbo.policies(policy_id, policy_number, customer_id, policy_type, coverage_amount, premium_amount, start_date, expiry_date, policy_status, auto_renew_enabled)
  VALUES ('20000000-0000-4000-8000-000000000002', 'RF-MT-2026-0002', '10000000-0000-4000-8000-000000000002', 'MOTOR', 850000, 17600, '2026-12-15', '2027-12-14', 'ACTIVE', 0);
IF NOT EXISTS (SELECT 1 FROM dbo.policies WHERE policy_id = '20000000-0000-4000-8000-000000000003')
  INSERT dbo.policies(policy_id, policy_number, customer_id, policy_type, coverage_amount, premium_amount, start_date, expiry_date, policy_status, auto_renew_enabled)
  VALUES ('20000000-0000-4000-8000-000000000003', 'RF-HL-2025-0003', '10000000-0000-4000-8000-000000000003', 'HEALTH', 1500000, 22100, '2025-12-01', '2026-11-30', 'EXPIRED', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.renewals WHERE renewal_id = '30000000-0000-4000-8000-000000000001')
  INSERT dbo.renewals(renewal_id, policy_id, renewal_cycle, renewal_status, proposed_premium, renewal_start_date, response_deadline, workflow_id)
  VALUES ('30000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001', 1, 'PENDING', 30100, '2027-12-20', '2027-12-05', NULL);
IF NOT EXISTS (SELECT 1 FROM dbo.renewals WHERE renewal_id = '30000000-0000-4000-8000-000000000002')
  INSERT dbo.renewals(renewal_id, policy_id, renewal_cycle, renewal_status, proposed_premium, renewal_start_date, response_deadline, workflow_id)
  VALUES ('30000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000002', 1, 'OFFERED', 18250, '2027-12-15', '2027-11-30', NULL);

IF NOT EXISTS (SELECT 1 FROM dbo.renewal_offers WHERE offer_id = '40000000-0000-4000-8000-000000000001')
  INSERT dbo.renewal_offers(offer_id, renewal_id, premium_amount, coverage_details, offer_version, offer_status)
  VALUES ('40000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001', 30100, N'{"plan":"Health Plus","coverage_amount":2500000,"deductible":10000}', 1, 'OFFERED');
IF NOT EXISTS (SELECT 1 FROM dbo.renewal_offers WHERE offer_id = '40000000-0000-4000-8000-000000000002')
  INSERT dbo.renewal_offers(offer_id, renewal_id, premium_amount, coverage_details, offer_version, offer_status)
  VALUES ('40000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000002', 18250, N'{"plan":"Motor Comprehensive","coverage_amount":850000,"deductible":5000}', 1, 'OFFERED');

IF NOT EXISTS (SELECT 1 FROM dbo.renewal_events WHERE event_id = '50000000-0000-4000-8000-000000000001')
  INSERT dbo.renewal_events(event_id, renewal_id, event_type, event_payload)
  VALUES ('50000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001', 'RENEWAL_CREATED', N'{"source":"demo_seed"}');
IF NOT EXISTS (SELECT 1 FROM dbo.renewal_events WHERE event_id = '50000000-0000-4000-8000-000000000002')
  INSERT dbo.renewal_events(event_id, renewal_id, event_type, event_payload)
  VALUES ('50000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000002', 'OFFER_ISSUED', N'{"source":"demo_seed"}');
