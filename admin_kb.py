from fastapi import APIRouter, Depends, Request, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette import status
from typing import Optional
from db import db_conn
from auth import admin_required
from rag import reindex_article, reindex_all
from fastapi.responses import JSONResponse


router = APIRouter(prefix="/admin/kb", tags=["admin-kb"])
templates = Jinja2Templates(directory="templates")

def _get_article_or_404(article_id: int):
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, title, content, updated_at FROM kb_articles WHERE id=%s", (article_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Articolo non trovato")
            return row

@router.get("/", response_class=HTMLResponse)
def kb_list(request: Request, q: Optional[str] = None, page: int = 1, per_page: int = 10, _user: str = Depends(admin_required)):
    offset = (page - 1) * per_page
    params = []
    where = ""
    if q:
        where = "WHERE title LIKE %s OR content LIKE %s"
        like = f"%{q}%"
        params.extend([like, like])

    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS c FROM kb_articles {where}", params)
            total = cur.fetchone()["c"]
            cur.execute(
                f"""SELECT id, title, LEFT(content, 300) AS content,
                           updated_at
                    FROM kb_articles
                    {where}
                    ORDER BY updated_at DESC, id DESC
                    LIMIT %s OFFSET %s""",
                (*params, per_page, offset)
            )
            rows = cur.fetchall()

    pages = max(1, (total + per_page - 1) // per_page)
    return templates.TemplateResponse(
        "admin_kb_list.html",
        {"request": request, "rows": rows, "q": q or "", "page": page, "pages": pages, "per_page": per_page}
    )

@router.get("/new", response_class=HTMLResponse)
def kb_new(request: Request, _user: str = Depends(admin_required)):
    return templates.TemplateResponse(
        "admin_kb_edit.html",
        {"request": request, "mode": "create", "article": {"id": None, "title": "", "content": ""}}
    )

@router.post("/create")
def kb_create(
    request: Request,
    title: str = Form(...),
    content: str = Form(...),
    _user: str = Depends(admin_required)
):
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO kb_articles (title, content, updated_at) VALUES (%s, %s, NOW())",
                (title.strip(), content.strip())
            )
    return RedirectResponse(url="/admin/kb/?created=1", status_code=status.HTTP_303_SEE_OTHER)

@router.get("/{article_id}/edit", response_class=HTMLResponse)
def kb_edit(request: Request, article_id: int, _user: str = Depends(admin_required)):
    art = _get_article_or_404(article_id)
    return templates.TemplateResponse(
        "admin_kb_edit.html",
        {"request": request, "mode": "edit", "article": art}
    )

@router.post("/{article_id}/update")
def kb_update(
    request: Request,
    article_id: int,
    title: str = Form(...),
    content: str = Form(...),
    _user: str = Depends(admin_required)
):
    _ = _get_article_or_404(article_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE kb_articles SET title=%s, content=%s, updated_at=NOW() WHERE id=%s",
                (title.strip(), content.strip(), article_id)
            )
    return RedirectResponse(url="/admin/kb/?updated=1", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{article_id}/delete")
def kb_delete(request: Request, article_id: int, _user: str = Depends(admin_required)):
    _ = _get_article_or_404(article_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM kb_articles WHERE id=%s", (article_id,))
    return RedirectResponse(url="/admin/kb/?deleted=1", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/reindex_all")
def kb_reindex_all(_user: str = Depends(admin_required)):
    n_articles, n_chunks = reindex_all()
    return JSONResponse({"ok": True, "articles": n_articles, "chunks": n_chunks})

@router.post("/{article_id}/reindex")
def kb_reindex_one(article_id: int, _user: str = Depends(admin_required)):
    n_chunks = reindex_article(article_id)
    if n_chunks == 0:
        raise HTTPException(status_code=404, detail="Articolo non trovato o vuoto")
    return JSONResponse({"ok": True, "chunks": n_chunks})