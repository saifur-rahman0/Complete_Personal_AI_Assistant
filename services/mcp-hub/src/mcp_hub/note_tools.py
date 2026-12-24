"""MCP tools for the user's notes. Private notes are never shown here, and every change can be undone."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub import planner_tools

_ITEM_HELP = "Its id, or words from its title"
_CONTENT_HELP = "Markdown. A line `- [ ] step` can be ticked off"
_MAX_LISTED = 25
_MAX_READ_CHARS = 12_000
_PREVIEW_CHARS = 100

Color = Literal["none", "blue", "green", "amber", "red", "purple"]


class ListNotesArgs(BaseModel):
    text: Optional[str] = Field(default=None, max_length=300, description="Search in title and text, also by meaning")
    notebook: Optional[str] = None
    tag: Optional[str] = None
    state: Literal["active", "archived", "deleted"] = "active"


class NoteItemArgs(BaseModel):
    item: str = Field(..., min_length=1, description=_ITEM_HELP)


class CreateNoteArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(default="", description=_CONTENT_HELP)
    notebook: Optional[str] = Field(default=None, max_length=60)
    tags: Optional[List[str]] = None
    color: Optional[Color] = None
    pinned: Optional[bool] = None


class AppendNoteArgs(NoteItemArgs):
    text: str = Field(..., min_length=1, description=_CONTENT_HELP)


class UpdateNoteArgs(NoteItemArgs):
    """Only the fields that are sent change."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    content: Optional[str] = Field(default=None, description="The whole new text. To change a part, use old_text and new_text")
    old_text: Optional[str] = Field(default=None, min_length=1, description="A part of the present text that occurs once")
    new_text: Optional[str] = Field(default=None, description="What takes its place; empty removes it")
    notebook: Optional[str] = Field(default=None, max_length=60)
    tags: Optional[List[str]] = Field(default=None, description="Replaces the present tags")
    color: Optional[Color] = None
    pinned: Optional[bool] = None


class CheckStepArgs(NoteItemArgs):
    step: str = Field(..., min_length=1, description="Words from the line")
    done: bool = True


def _call(method: str, path: str, body: Any = None, correlation_id: Optional[str] = None, **params: Any) -> Any:
    sent = {"by": "assistant", **{k: v for k, v in params.items() if v}}
    return planner_tools.service_call(method, f"/api/v1/notes{path}", body, params=sent, correlation_id=correlation_id)


def _title(note: Dict[str, Any]) -> str:
    return note.get("title") or (note.get("preview") or "").split("\n")[0][:60] or "Untitled"


def find_note(wanted: str, state: str, correlation_id: Optional[str]) -> Dict[str, Any]:
    """The one note that is meant: by its title, or else by its text."""
    notes = [{**n, "title": _title(n)} for n in _call("GET", "", correlation_id=correlation_id, state=state)["items"]]
    by_title = [n for n in notes if n["id"] == wanted or wanted.strip().lower() in n["title"].lower()]
    if not by_title:
        hits = _call("GET", "", correlation_id=correlation_id, state=state, q=wanted)["items"]
        if len(hits) == 1:
            return hits[0]
        if hits:
            notes = [{**n, "title": _title(n)} for n in hits]
            names = "; ".join(f"{n['title']} (id {n['id']})" for n in notes[:6])
            raise ValueError(f"No title matches '{wanted}', but these notes contain it. Ask which one is meant: {names}")
    # Two notes with a similar title are told apart by when they were changed.
    return planner_tools.find_item([{**n, "due_at": n["updated_at"]} for n in notes], wanted)


def _line(note: Dict[str, Any]) -> str:
    parts = [_title(note), note["notebook"], f"changed {planner_tools._local(note['updated_at'])}"]
    if note.get("tags"):
        parts.append(" ".join(f"#{tag}" for tag in note["tags"]))
    if note.get("steps_total"):
        parts.append(f"steps {note['steps_done']}/{note['steps_total']}")
    if note.get("pinned"):
        parts.append("pinned")
    return " | ".join(parts)


def _done(verb: str, note: Dict[str, Any]) -> Dict[str, Any]:
    return {"message": f"{verb}: {_line(note)}", "note": {**note, "content": (note.get("content") or "")[:_MAX_READ_CHARS]}}


def _list(a: ListNotesArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = _call("GET", "", correlation_id=correlation_id, state=a.state, notebook=a.notebook, tag=a.tag, q=a.text)["items"]
    lines = []
    for note in found[:_MAX_LISTED]:
        preview = " ".join((note.get("preview") or "").split())[:_PREVIEW_CHARS]
        lines.append(f"- {_line(note)} (id {note['id']})" + (f"\n  {preview}" if preview else ""))
    more = f"\n…and {len(found) - _MAX_LISTED} more" if len(found) > _MAX_LISTED else ""
    return {"message": f"{len(found)} note(s)\n" + "\n".join(lines) + more, "total": len(found), "items": found[:_MAX_LISTED]}


def _linked(note_id: str, correlation_id: Optional[str]) -> str:
    """The open tasks and reminders of a note, one line each."""
    todos = planner_tools._todos(correlation_id, status="open", note_id=note_id)
    reminders = planner_tools.service_call("GET", "/api/v1/reminders", params={"note_id": note_id}, correlation_id=correlation_id)["items"]
    lines = [f"- Task: {planner_tools._line({**t, 'note_id': None})} (id {t['id']})" for t in todos]
    lines += [
        f"- Reminder: {planner_tools._line({**r, 'note_id': None})} (id {r['id']})"
        for r in reminders if r["status"] in ("pending", "due")
    ]
    return "\n\nLinked to this note:\n" + "\n".join(lines) if lines else ""


def _read(a: NoteItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    note = _call("GET", f"/{find_note(a.item, 'active', correlation_id)['id']}", correlation_id=correlation_id)
    text = note["content"]
    cut = f"\n…(the first {_MAX_READ_CHARS} of {len(text)} characters)" if len(text) > _MAX_READ_CHARS else ""
    return {"message": f"{_line(note)}\n\n{text[:_MAX_READ_CHARS] or '(empty)'}{cut}{_linked(note['id'], correlation_id)}", "note": {**note, "content": text[:_MAX_READ_CHARS]}}


def _create(a: CreateNoteArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    return _done("Note saved", _call("POST", "", a.model_dump(exclude_none=True), correlation_id))


def _append(a: AppendNoteArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = find_note(a.item, "active", correlation_id)
    return _done("Added to note", _call("POST", f"/{found['id']}/append", {"text": a.text}, correlation_id))


def _rewrite(note: Dict[str, Any], old: str, new: str) -> str:
    times = note["content"].count(old)
    if times != 1:
        raise ValueError(f"old_text must occur exactly once in the note, but it occurs {times} times. Read the note first.")
    return note["content"].replace(old, new)


def _update(a: UpdateNoteArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = find_note(a.item, "active", correlation_id)
    body = a.model_dump(exclude_none=True, exclude={"item", "old_text", "new_text"})
    if a.old_text is not None:
        note = _call("GET", f"/{found['id']}", correlation_id=correlation_id)
        body.update(content=_rewrite(note, a.old_text, a.new_text or ""), base_version=note["version"])
    if not body:
        raise ValueError("Say what to change.")
    return _done("Note changed", _call("PATCH", f"/{found['id']}", body, correlation_id))


def _check(a: CheckStepArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = find_note(a.item, "active", correlation_id)
    note = _call("GET", f"/{found['id']}", correlation_id=correlation_id)
    lines = note["content"].split("\n")
    steps = [
        {"id": str(i), "title": match.group(3).strip(), "status": ""}
        for i, line in enumerate(lines) if (match := re.match(r"(\s*[-*] \[)([ xX])\]\s*(.*)", line))
    ]
    step = planner_tools.find_item(steps, a.step)
    at = int(step["id"])
    lines[at] = re.sub(r"\[[ xX]\]", "[x]" if a.done else "[ ]", lines[at], count=1)
    body = {"content": "\n".join(lines), "base_version": note["version"]}
    return _done(f"'{step['title']}' {'ticked off' if a.done else 'open again'}", _call("PATCH", f"/{found['id']}", body, correlation_id))


def _on_note(verb: str, method: str, suffix: str = "", *states: str) -> Callable[..., Dict[str, Any]]:
    def run(a: NoteItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        problem: Optional[ValueError] = None
        for state in states or ("active",):
            try:
                found = find_note(a.item, state, correlation_id)
                return _done(verb, _call(method, f"/{found['id']}{suffix}", correlation_id=correlation_id))
            except ValueError as e:
                problem = problem or e
        raise problem or ValueError("This note does not exist.")

    return run


def _notebooks(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = _call("GET", "/overview", correlation_id=correlation_id)
    books = ", ".join(f"{b['name']} ({b['count']})" for b in found["notebooks"]) or "none"
    tags = ", ".join(f"#{t['name']} ({t['count']})" for t in found["tags"]) or "none"
    return {"message": f"{found['active']} note(s). Notebooks: {books}. Tags: {tags}.", **found}


def register_note_tools(server: MCPNamespaceServer) -> None:
    """Deleting moves a note to the trash and every edit can be undone, so none of these tools needs an approval."""
    tool = server.register_tool
    tool("list_notes", "List or search the user's notes, also by meaning.", _list, args_model=ListNotesArgs, read_only=True, taint_output="untrusted")
    tool("read_note", "Read the whole text of one note, with the tasks and reminders that belong to it.", _read, args_model=NoteItemArgs, read_only=True, taint_output="untrusted")
    tool("list_notebooks", "Names of the notebooks and tags with their number of notes.", _notebooks, read_only=True)
    tool("create_note", "Write a new note.", _create, args_model=CreateNoteArgs)
    tool("append_to_note", "Add text at the end of a note.", _append, args_model=AppendNoteArgs)
    tool("update_note", "Change a note's text, title, notebook, tags, colour or pin.", _update, args_model=UpdateNoteArgs)
    tool("check_note_step", "Tick a `- [ ]` line of a note off, or open it again.", _check, args_model=CheckStepArgs)
    tool("archive_note", "Put a note aside without deleting it.", _on_note("Note archived", "POST", "/archive"), args_model=NoteItemArgs)
    tool("delete_note", "Move a note to the trash. Can be undone with restore_note.", _on_note("Note moved to the trash", "DELETE"), args_model=NoteItemArgs)
    tool(
        "restore_note", "Bring a note back from the trash or the archive.",
        _on_note("Note is back", "POST", "/restore", "deleted", "archived"), args_model=NoteItemArgs,
    )
    tool("undo_note_change", "Bring back the text a note had before its last change.", _on_note("Last change undone", "POST", "/undo"), args_model=NoteItemArgs)
