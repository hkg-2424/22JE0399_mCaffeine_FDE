# Deployment Guide — PEP Procurement Hub (Free-Tier Supabase + Render + GitHub)

This guide covers setting up the required free-tier hosted services without a credit card.

## 1. Supabase Setup (PostgreSQL + Private Object Storage)

1. Sign in to [Supabase](https://supabase.com) and create a new project named **`pep-procurement-hub`** (choose Mumbai `ap-south-1` or Singapore `ap-southeast-1` region, free tier).
2. **Database Connection String (`DATABASE_URL`)**:
   - Go to **Project Settings -> Database -> Connection string -> URI** (Transaction or Session pooler works great on Render IPv4; if using direct connection fails on IPv4, pick **Session pooler** URI on port `5432` or `6543`).
   - Replace `[YOUR-PASSWORD]` with your database password.
   - Ensure `?sslmode=require` is appended.
3. **Private Storage Bucket (`purchase-orders`)**:
   - Go to **Storage -> New bucket**.
   - Name: **`purchase-orders`**.
   - **Public bucket**: **OFF** (keep it private!).
4. **Storage Credentials**:
   - Go to **Project Settings -> API**.
   - Copy **Project URL** -> `SUPABASE_URL`.
   - Copy **`service_role` secret key** -> `SUPABASE_SERVICE_ROLE_KEY`. (Never expose this key in client HTML/JS or Git.)
5. **Initialize Schema & Seed Demo Accounts** (optional manual SQL, or let `app.py` / `seed.py` auto-create tables):
   - You can also run `database/schema.sql` inside **Supabase -> SQL Editor**, then run `python -m database.seed` once with `DATABASE_URL` set.

## 2. GitHub Repository Setup

1. Create a **Public** GitHub repository named **`22JE0399_mCaffeine_FDE`**.
2. Push local `main` branch after verifying `.env` and `reference/` are excluded by `.gitignore`:
   ```bash
   git remote add origin https://github.com/<your-username>/22JE0399_mCaffeine_FDE.git
   git push -u origin main
   ```

## 3. Render Free-Tier Web Service Setup

1. Sign in to [Render](https://render.com) and click **New + -> Web Service** (or **Blueprint** using `render.yaml`).
2. Connect the public GitHub repository `22JE0399_mCaffeine_FDE`.
3. Configure service settings:
   - **Name**: `pep-procurement-hub`
   - **Runtime**: `Python 3`
   - **Instance Type**: `Free`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60 "app:create_app()"`
   - **Health Check Path**: `/health`
4. Add **Environment Variables** in the Render dashboard:
   - `FLASK_ENV=production`
   - `SECRET_KEY=<generate-strong-random-hex>`
   - `WTF_CSRF_ENABLED=true`
   - `SESSION_COOKIE_SECURE=true`
   - `STORAGE_BACKEND=supabase`
   - `SUPABASE_STORAGE_BUCKET=purchase-orders`
   - `DATABASE_URL=<your-supabase-postgres-uri>`
   - `SUPABASE_URL=<your-supabase-project-url>`
   - `SUPABASE_SERVICE_ROLE_KEY=<your-supabase-service-role-key>`
   - `DEMO_CREATOR1_PASSWORD=<disposable-demo-password>`
   - `DEMO_CREATOR2_PASSWORD=<disposable-demo-password>`
   - `DEMO_APPROVER1_PASSWORD=<disposable-demo-password>`
   - `DEMO_LEAD1_PASSWORD=<disposable-demo-password>`
5. Deploy and verify `GET https://<your-app>.onrender.com/health` returns `200 {"status": "ok", "database": "connected"}`.

## 4. Free-Tier Operational Notes

- **Render Free Tier Cold Starts**: Spins down after ~15 minutes of inactivity; the first request after idle takes 30–60 seconds. RAM limit is 512 MB, and local disk is ephemeral (hence PDFs live in Supabase Storage, never Render disk).
- **Supabase Free Tier Auto-Pause**: Free projects pause after ~7 days of zero DB/API activity. Before review, hit `/health` or click **Restore project** in the Supabase dashboard if paused.
