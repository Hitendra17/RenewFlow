-- Run once against the empty renewflow database as the Azure SQL administrator.
-- Use generated hexadecimal passwords (avoid SQLCMD variable escaping ambiguity).
CREATE USER [renewflow_app] WITH PASSWORD = '$(RuntimePassword)';
ALTER ROLE [db_datareader] ADD MEMBER [renewflow_app];
ALTER ROLE [db_datawriter] ADD MEMBER [renewflow_app];

CREATE USER [renewflow_migrator] WITH PASSWORD = '$(MigrationPassword)';
ALTER ROLE [db_datareader] ADD MEMBER [renewflow_migrator];
ALTER ROLE [db_datawriter] ADD MEMBER [renewflow_migrator];
ALTER ROLE [db_ddladmin] ADD MEMBER [renewflow_migrator];
