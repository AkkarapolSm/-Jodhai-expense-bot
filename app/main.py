from fastapi import FastAPI
from app.routers.email_webhook import router as email_router
from app.routers.google_auth import router as google_auth_router
from app.routers.line_webhook import router as line_router
from app.routers.pages import router as pages_router
from app.routers.reports import router as reports_router

app = FastAPI(title="Email-to-LINE Expense Tracker", version="1.0.0")

app.include_router(pages_router)
app.include_router(email_router)
app.include_router(line_router)
app.include_router(reports_router)
app.include_router(google_auth_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
