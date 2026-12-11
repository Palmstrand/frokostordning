import re
from io import BytesIO
from pathlib import Path

from PIL import Image

MAX_MENU_BYTES = 5 * 1024 * 1024
MAX_MENU_IMAGES = 4
MENU_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf"}


class MenuLimitError(Exception):
    pass


def get_menu(connection, slot):
    return connection.execute(
        "SELECT filename, content_type, content, rotation FROM menu WHERE id = ?",
        (slot,),
    ).fetchone()


def list_menus(connection):
    rows = connection.execute(
        "SELECT id, content_type FROM menu ORDER BY id"
    ).fetchall()
    return [
        {"id": menu_id, "content_type": content_type} for menu_id, content_type in rows
    ]


def menu_metadata(upload_name):
    filename = Path((upload_name or "").replace("\\", "/")).name
    content_type = MENU_TYPES.get(Path(filename).suffix.lower())
    if content_type is None or any(
        ord(char) < 32 or ord(char) == 127 for char in filename
    ):
        raise ValueError("Menuen skal være en JPEG- eller PDF-fil")
    return filename, content_type


def is_valid_menu(content, content_type):
    if content_type == "image/jpeg":
        try:
            with Image.open(BytesIO(content), formats=["JPEG"]) as image:
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            return False
        return True
    return re.match(
        rb"%PDF-[12]\.[0-9][\r\n]", content
    ) is not None and content.rstrip().endswith(b"%%EOF")


def save_menu(connection, slot, filename, content_type, content):
    current = (
        None
        if slot is None
        else connection.execute(
            "SELECT content_type FROM menu WHERE id = ?", (slot,)
        ).fetchone()
    )
    if current is None or current[0] != content_type:
        count = connection.execute(
            "SELECT COUNT(*) FROM menu WHERE content_type = ?", (content_type,)
        ).fetchone()[0]
        if count >= MAX_MENU_IMAGES:
            message = "Du kan højst tilføje 4 billeder. Slet et billede for at tilføje et nyt."
            if content_type == "application/pdf":
                message = "Du kan højst tilføje 4 PDF-filer."
            raise MenuLimitError(message)

    if slot is None:
        result = connection.execute(
            "INSERT INTO menu (filename, content_type, content) VALUES (?, ?, ?)",
            (filename, content_type, content),
        )
        return result.lastrowid

    connection.execute(
        """
        INSERT INTO menu (id, filename, content_type, content)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET filename = excluded.filename,
            content_type = excluded.content_type, content = excluded.content, rotation = 0
    """,
        (slot, filename, content_type, content),
    )
    return slot


def delete_menu(connection, slot):
    return connection.execute("DELETE FROM menu WHERE id = ?", (slot,)).rowcount > 0


def rotate_menu(connection, slot, angle):
    result = connection.execute(
        """
        UPDATE menu SET rotation = (rotation + ? + 360) % 360
        WHERE id = ? AND content_type = 'image/jpeg'
    """,
        (angle, slot),
    )
    return result.rowcount > 0
