# Connect RenewFlow to Azure SQL

## Provision

1. Create an Azure SQL logical server and database named `renewflow`.
2. Configure firewall/private endpoint rules for the machine or container environment that will connect. Keep public access disabled when private networking is available.
3. Create a dedicated database principal for the application with only required data permissions. Do not use the server administrator credentials in the app.
4. Install Microsoft ODBC Driver 18 and unixODBC wherever the app runs `mssql+aioodbc`.

## Configure and migrate

Put the following in the untracked local `.env` file (copy `.env.example` first):

```dotenv
DATABASE_URL=mssql+aioodbc://renewflow_app:URL_ENCODED_PASSWORD@your-server.database.windows.net:1433/renewflow?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no
```

Use percent-encoding for special characters in the username or password. Then run:

```sh
cd backend
pip install -e .
alembic upgrade head
```

This creates the SQLAlchemy tables. For a direct SQL provisioning route, run `infrastructure/azure/schema.sql` in the empty database instead. Do not run both routes because the tables already exist. Add the sample records with `infrastructure/azure/seed.sql` after either route.

The API and Temporal worker both read `DATABASE_URL`; deploy the same value to both services. Use a Key Vault reference or managed identity based secret delivery in Azure, not a committed `.env` file. SQLite is used locally by default. Azure SQL is only the business store; Temporal workflow history must be hosted separately, such as Temporal Cloud.

## Container note

`Dockerfile.backend` can install unixODBC and Microsoft's ODBC Driver 18 when `INSTALL_ODBC_DRIVER=true`; the Azure build script sets this flag. Keep `DATABASE_URL` in Key Vault and grant the Container Apps runtime identity read access. The Azure deployment runbook creates SQL firewall rules for the Container Apps environment's outbound IPs and the explicitly listed deployment operator IP.
