# TrainerSync frontend

The React and Vite web client is a separately deployable app. It calls the API gateway and backend services; it does not contain backend service code.

## Local development

From this folder, create `.env` from `.env.example`, set the OAuth and frontend settings, then run:

```powershell
npm install
npm run dev
```

Create a production bundle with `npm run build`. The production container is defined in `Dockerfile`.
