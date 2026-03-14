"""Folder endpoints: CRUD for organizing transcripts."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from models import Folder, Transcript

router = APIRouter(prefix="/api/folders", tags=["folders"])

FOLDER_COLORS = [
    "#6366f1", "#06b6d4", "#10b981", "#f59e0b",
    "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6",
]


@router.get("")
async def list_folders(db: AsyncSession = Depends(get_db)):
    """List all folders with transcript counts."""
    stmt = select(Folder).order_by(Folder.name)
    result = await db.execute(stmt)
    folders = result.scalars().all()

    items = []
    for f in folders:
        count_stmt = select(func.count(Transcript.id)).where(Transcript.folder_id == f.id)
        count = (await db.execute(count_stmt)).scalar() or 0
        items.append({
            "id": f.id,
            "name": f.name,
            "color": f.color,
            "count": count,
        })

    return {"items": items}


@router.post("")
async def create_folder(body: dict, db: AsyncSession = Depends(get_db)):
    """Create a new folder."""
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Name is required")

    # Pick a color based on existing folder count
    count_stmt = select(func.count(Folder.id))
    count = (await db.execute(count_stmt)).scalar() or 0
    color = body.get("color") or FOLDER_COLORS[count % len(FOLDER_COLORS)]

    folder = Folder(name=name, color=color)
    db.add(folder)
    await db.commit()
    await db.refresh(folder)

    return {"id": folder.id, "name": folder.name, "color": folder.color, "count": 0}


@router.put("/{folder_id}")
async def update_folder(folder_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Rename folder or change color."""
    stmt = select(Folder).where(Folder.id == folder_id)
    result = await db.execute(stmt)
    folder = result.scalar_one_or_none()
    if not folder:
        raise HTTPException(404, "Folder not found")

    if "name" in body:
        folder.name = body["name"].strip()
    if "color" in body:
        folder.color = body["color"]

    await db.commit()
    return {"ok": True}


@router.delete("/{folder_id}")
async def delete_folder(folder_id: int, db: AsyncSession = Depends(get_db)):
    """Delete folder. Transcripts in it go to 'unfiled'."""
    stmt = select(Folder).where(Folder.id == folder_id)
    result = await db.execute(stmt)
    folder = result.scalar_one_or_none()
    if not folder:
        raise HTTPException(404, "Folder not found")

    # Unfile transcripts
    t_stmt = select(Transcript).where(Transcript.folder_id == folder_id)
    t_result = await db.execute(t_stmt)
    for t in t_result.scalars():
        t.folder_id = None

    await db.delete(folder)
    await db.commit()
    return {"ok": True}
