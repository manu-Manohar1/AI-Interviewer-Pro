# AI Interviewer Pro

## Project structure

### Frontend (Create React App)
- `frontend/ai-interviewer-frontend/`
  - `src/App.js`
  - `src/api/api.js`
  - `src/pages/`
  - `src/components/`
  - `package.json`
  - `vercel.json`
  - `.env.example`

### Backend (FastAPI)
- `backend/`
  - `app/main.py`
  - `app/database.py`
  - `app/routers/`
  - `alembic/env.py`
  - `alembic/versions/`
  - `alembic.ini`
  - `Dockerfile`
  - `requirements.txt`

## Run locally

### Backend
1. `cd backend`
2. Create and activate a Python 3.11 virtual environment
3. `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and fill in `DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`, and `CORS_ORIGINS`
5. `uvicorn app.main:app --reload`

### Frontend
1. `cd frontend/ai-interviewer-frontend`
2. `npm install --legacy-peer-deps`
3. Copy `.env.example` to `.env` and set `REACT_APP_API_URL` (e.g. `http://127.0.0.1:8000/api/v1`)
4. `npm start`

The backend exposes a health check at `/health` and API routes under `/api/v1`.
