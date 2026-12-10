# RenewFlow frontend

The frontend is a React + TypeScript application built with Vite and Tailwind CSS. It calls the FastAPI service directly and displays live business records; it does not ship a separate mock data layer.

## Run it locally

Use the full stack with Docker Compose:

```sh
cp .env.example .env
docker compose up --build
```

Open `http://localhost:5173`. The application API base URL defaults to `http://localhost:8000/api/v1`. For standalone Vite development, start the backend and run:

```sh
cd frontend
npm install
npm run dev
```

To point at a different backend, export `VITE_API_BASE_URL` before building or starting Vite, for example `VITE_API_BASE_URL=http://localhost:8000/api/v1`.

## Included workspaces

- Administrator: portfolio overview, customer and policy creation, renewal operations, workflow status, payment history.
- Agent: renewal follow-up queue, task resolution, and escalation.
- Customer: policy and offer view, renewal decision, and payment request.

Records, task outcomes, decisions, and payments use the API. If the backend has no seed records, the UI shows empty states. Forms surface validation and API errors; list pages include refresh and search.

## Authentication limitation

The sign-in view and role selector are demonstration UI only. There is no user identity, password verification, access token, or role enforcement in the backend. Do not expose this build to real customers or treat the role selector as an access control boundary. Authentication and authorization need to be implemented server-side before production use.

## Validation

```sh
npm run lint
npm run build
```

The frontend calls the admin metrics, agent task, payment list, and workflow monitor APIs added for this phase in addition to the existing domain, renewal, notice, and decision APIs.
