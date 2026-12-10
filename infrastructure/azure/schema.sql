-- RenewFlow Azure SQL schema. Use this OR the Alembic migration path, not both.
CREATE TABLE dbo.customers (
  customer_id nvarchar(36) NOT NULL CONSTRAINT pk_customers PRIMARY KEY,
  first_name nvarchar(100) NOT NULL, last_name nvarchar(100) NOT NULL,
  email nvarchar(254) NOT NULL CONSTRAINT uq_customers_email UNIQUE,
  phone nvarchar(30) NULL, communication_preferences nvarchar(200) NOT NULL CONSTRAINT df_customer_preferences DEFAULT 'email',
  created_at datetimeoffset NOT NULL CONSTRAINT df_customer_created DEFAULT SYSUTCDATETIME()
);
CREATE TABLE dbo.policies (
  policy_id nvarchar(36) NOT NULL CONSTRAINT pk_policies PRIMARY KEY,
  policy_number nvarchar(40) NOT NULL CONSTRAINT uq_policy_number UNIQUE,
  customer_id nvarchar(36) NOT NULL, policy_type nvarchar(40) NOT NULL,
  coverage_amount decimal(14,2) NOT NULL, premium_amount decimal(12,2) NOT NULL,
  start_date date NOT NULL, expiry_date date NOT NULL,
  policy_status nvarchar(20) NOT NULL CONSTRAINT df_policy_status DEFAULT 'ACTIVE',
  auto_renew_enabled bit NOT NULL CONSTRAINT df_policy_auto_renew DEFAULT 0,
  created_at datetimeoffset NOT NULL CONSTRAINT df_policy_created DEFAULT SYSUTCDATETIME(),
  updated_at datetimeoffset NOT NULL CONSTRAINT df_policy_updated DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_policy_customer FOREIGN KEY(customer_id) REFERENCES dbo.customers(customer_id),
  CONSTRAINT ck_policy_status CHECK(policy_status IN ('ACTIVE','CANCELLED','EXPIRED','UNDER_REVIEW')),
  CONSTRAINT ck_policy_coverage_positive CHECK(coverage_amount > 0),
  CONSTRAINT ck_policy_premium_positive CHECK(premium_amount > 0)
);
CREATE INDEX ix_policy_customer ON dbo.policies(customer_id);
CREATE INDEX ix_policy_expiry_status ON dbo.policies(policy_status, expiry_date);
CREATE TABLE dbo.renewals (
  renewal_id nvarchar(36) NOT NULL CONSTRAINT pk_renewals PRIMARY KEY,
  policy_id nvarchar(36) NOT NULL, renewal_cycle int NOT NULL,
  renewal_status nvarchar(30) NOT NULL CONSTRAINT df_renewal_status DEFAULT 'PENDING',
  proposed_premium decimal(12,2) NOT NULL, renewal_start_date date NOT NULL, response_deadline date NOT NULL,
  workflow_id nvarchar(200) NULL, created_at datetimeoffset NOT NULL CONSTRAINT df_renewal_created DEFAULT SYSUTCDATETIME(),
  updated_at datetimeoffset NOT NULL CONSTRAINT df_renewal_updated DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_renewal_policy FOREIGN KEY(policy_id) REFERENCES dbo.policies(policy_id),
  CONSTRAINT uq_renewal_policy_cycle UNIQUE(policy_id, renewal_cycle),
  CONSTRAINT ck_renewal_status CHECK(renewal_status IN ('PENDING','OFFERED','ACCEPTED','DECLINED','RENEWED','LAPSED','ESCALATED','MANUAL_REVIEW')),
  CONSTRAINT ck_renewal_cycle_positive CHECK(renewal_cycle > 0),
  CONSTRAINT ck_renewal_premium_positive CHECK(proposed_premium > 0)
);
CREATE INDEX ix_renewal_status_deadline ON dbo.renewals(renewal_status, response_deadline);
CREATE UNIQUE INDEX uq_renewal_workflow_id ON dbo.renewals(workflow_id) WHERE workflow_id IS NOT NULL;
CREATE TABLE dbo.renewal_offers (
  offer_id nvarchar(36) NOT NULL CONSTRAINT pk_renewal_offers PRIMARY KEY, renewal_id nvarchar(36) NOT NULL,
  premium_amount decimal(12,2) NOT NULL, coverage_details nvarchar(max) NOT NULL, offer_version int NOT NULL,
  offer_status nvarchar(20) NOT NULL CONSTRAINT df_offer_status DEFAULT 'OFFERED',
  created_at datetimeoffset NOT NULL CONSTRAINT df_offer_created DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_offer_renewal FOREIGN KEY(renewal_id) REFERENCES dbo.renewals(renewal_id),
  CONSTRAINT uq_offer_version UNIQUE(renewal_id, offer_version),
  CONSTRAINT ck_offer_premium_positive CHECK(premium_amount > 0),
  CONSTRAINT ck_offer_version_positive CHECK(offer_version > 0)
);
CREATE TABLE dbo.renewal_notices (
  notice_id nvarchar(36) NOT NULL CONSTRAINT pk_renewal_notices PRIMARY KEY, renewal_id nvarchar(36) NOT NULL,
  notification_type nvarchar(30) NOT NULL, channel nvarchar(20) NOT NULL,
  delivery_status nvarchar(20) NOT NULL CONSTRAINT df_notice_status DEFAULT 'QUEUED', attempt_count int NOT NULL CONSTRAINT df_notice_attempts DEFAULT 0, last_error nvarchar(max) NULL, sent_at datetimeoffset NULL,
  provider_reference nvarchar(200) NULL, idempotency_key nvarchar(200) NOT NULL CONSTRAINT uq_notice_idempotency UNIQUE,
  CONSTRAINT fk_notice_renewal FOREIGN KEY(renewal_id) REFERENCES dbo.renewals(renewal_id)
);
CREATE INDEX ix_notice_renewal ON dbo.renewal_notices(renewal_id);
CREATE TABLE dbo.payments (
  payment_id nvarchar(36) NOT NULL CONSTRAINT pk_payments PRIMARY KEY, renewal_id nvarchar(36) NOT NULL,
  amount decimal(12,2) NOT NULL, payment_status nvarchar(20) NOT NULL CONSTRAINT df_payment_status DEFAULT 'PENDING',
  verification_attempts int NOT NULL CONSTRAINT df_payment_verification_attempts DEFAULT 0, verified_at datetimeoffset NULL, last_error nvarchar(max) NULL,
  gateway_reference nvarchar(200) NULL, idempotency_key nvarchar(200) NOT NULL CONSTRAINT uq_payment_idempotency UNIQUE,
  created_at datetimeoffset NOT NULL CONSTRAINT df_payment_created DEFAULT SYSUTCDATETIME(),
  updated_at datetimeoffset NOT NULL CONSTRAINT df_payment_updated DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_payment_renewal FOREIGN KEY(renewal_id) REFERENCES dbo.renewals(renewal_id),
  CONSTRAINT ck_payment_status CHECK(payment_status IN ('PENDING','PROCESSING','SUCCEEDED','DECLINED','UNKNOWN','REFUNDED')),
  CONSTRAINT ck_payment_amount_positive CHECK(amount > 0)
);
CREATE INDEX ix_payment_renewal ON dbo.payments(renewal_id);
CREATE TABLE dbo.agent_tasks (
  task_id nvarchar(36) NOT NULL CONSTRAINT pk_agent_tasks PRIMARY KEY, renewal_id nvarchar(36) NOT NULL,
  assigned_agent_id nvarchar(36) NULL, task_type nvarchar(40) NOT NULL, idempotency_key nvarchar(200) NULL,
  task_status nvarchar(20) NOT NULL CONSTRAINT df_task_status DEFAULT 'OPEN', due_date date NOT NULL,
  resolution nvarchar(max) NULL, created_at datetimeoffset NOT NULL CONSTRAINT df_task_created DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_task_renewal FOREIGN KEY(renewal_id) REFERENCES dbo.renewals(renewal_id),
  CONSTRAINT ck_task_status CHECK(task_status IN ('OPEN','IN_PROGRESS','RESOLVED','ESCALATED'))
);
CREATE INDEX ix_task_status_due ON dbo.agent_tasks(task_status, due_date);
CREATE UNIQUE INDEX uq_agent_task_idempotency ON dbo.agent_tasks(idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE TABLE dbo.renewal_events (
  event_id nvarchar(36) NOT NULL CONSTRAINT pk_renewal_events PRIMARY KEY, renewal_id nvarchar(36) NOT NULL,
  event_type nvarchar(50) NOT NULL, event_key nvarchar(200) NULL, event_payload nvarchar(max) NOT NULL CONSTRAINT df_event_payload DEFAULT '{}',
  created_at datetimeoffset NOT NULL CONSTRAINT df_event_created DEFAULT SYSUTCDATETIME(),
  CONSTRAINT fk_event_renewal FOREIGN KEY(renewal_id) REFERENCES dbo.renewals(renewal_id)
);
CREATE INDEX ix_event_renewal_created ON dbo.renewal_events(renewal_id, created_at);
CREATE UNIQUE INDEX uq_renewal_event_idempotency ON dbo.renewal_events(event_key) WHERE event_key IS NOT NULL;
CREATE TABLE dbo.audit_logs (
  audit_id nvarchar(36) NOT NULL CONSTRAINT pk_audit_logs PRIMARY KEY, actor_id nvarchar(36) NULL,
  action nvarchar(100) NOT NULL, entity_type nvarchar(50) NOT NULL, entity_id nvarchar(36) NOT NULL,
  occurred_at datetimeoffset NOT NULL CONSTRAINT df_audit_occurred DEFAULT SYSUTCDATETIME(), metadata_json nvarchar(max) NOT NULL CONSTRAINT df_audit_metadata DEFAULT '{}'
);
CREATE INDEX ix_audit_entity ON dbo.audit_logs(entity_type, entity_id, occurred_at);
