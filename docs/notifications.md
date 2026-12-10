# Notifications and customer response flow

`app.integrations.notifications.providers` defines the asynchronous provider interface. The default `mock` implementation records safe delivery references in process memory and supports `MOCK_EMAIL_FAILURES` / `MOCK_SMS_FAILURES` for local retry exercises. The `azure` implementation uses Azure Communication Services Email and SMS behind the same interface; install optional packages with `pip install -e '.[azure]'` or build containers with `INSTALL_AZURE_EXTRAS=true`.

Configure provider selection and Azure credentials in the local untracked `.env` file or the deployment secret store:

```dotenv
NOTIFICATION_PROVIDER=mock
ACS_CONNECTION_STRING=
ACS_EMAIL_SENDER=
ACS_SMS_FROM=
RENEWAL_PORTAL_URL=http://localhost:5173/renewal
```

To enable ACS, set `NOTIFICATION_PROVIDER=azure`, configure the Email Communication resource's verified sender, and provide an ACS SMS-enabled sender number for SMS. ACS email uses `EmailClient.begin_send`; SMS uses `SmsClient.send`. The SDK calls execute in threads so synchronous client calls do not block the async Temporal Activity worker. See Microsoft's [ACS email quickstart](https://learn.microsoft.com/en-us/azure/communication-services/quickstarts/email/send-email) and [ACS SMS client docs](https://learn.microsoft.com/en-us/python/api/azure-communication-sms/azure.communication.sms.smsclient?view=azure-python).

The Temporal Activity creates idempotent notice rows, attempts each opted-in email/SMS channel, updates `QUEUED` → `SENDING` → `SENT` or `FAILED`, records attempt count/provider reference and sanitized error, and adds renewal event/audit history. Temporal retries transient provider errors; already `SENT` channels are skipped on a retry. Local mock delivery deduplicates by idempotency key. ACS provider APIs do not offer an end-to-end exactly-once guarantee for an ambiguous network timeout, so a timeout after remote acceptance may cause a duplicate attempt; the database preserves the attempt trail for reconciliation. Unsupported postal preferences and missing phone destinations are recorded as failed delivery attempts.

Read delivery history at `GET /api/v1/renewals/{renewal_id}/notices`. The customer portal link is included in the renewal message. Customers respond via `POST /api/v1/renewals/{renewal_id}/decision`; this endpoint forwards a Temporal signal and the workflow records the decision. Authentication and customer-to-policy ownership checks are not yet implemented, so keep the API on a trusted development network until the later security phase.
