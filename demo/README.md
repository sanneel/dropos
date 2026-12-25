# Static demo

What Vercel serves (see `vercel.json`): the real pages from `backend/frontend`, with `demo.js`
answering every `/api` call from `fixtures.json`. No server, no database, no login, nothing is saved.

Record the sample data again (needs an empty Postgres database):

```bash
DATABASE_URL=postgresql://... python demo/tools/seed.py
AUTH_DISABLED=1 DROPOS_BACKGROUND=0 DATABASE_URL=postgresql://... uvicorn main:app   # from backend/
python demo/tools/record.py http://localhost:8000
bash demo/build.sh                                               # writes dist/
```
