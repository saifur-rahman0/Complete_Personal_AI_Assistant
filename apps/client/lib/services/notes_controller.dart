import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';

/// The user's notes. What is typed is saved by itself, and Jarvis may change the same note at any time.
class NotesController extends ChangeNotifier {
  static const _textFields = {'title', 'content'};

  final PlannerRequest _request;
  final Duration saveDelay;
  final Duration retryDelay;

  List<Note> notes = [];
  NotesOverview overview = const NotesOverview();
  bool isLoaded = false;

  /// The names of all notes in use by their id, whatever the list shows.
  Map<String, String> names = {};

  // What the list shows.
  NoteState state = NoteState.active;
  String? notebook;
  String? tag;
  String search = '';

  /// The note in the editor, as the user sees it.
  Note? open;

  /// Grows whenever the text of [open] came from the service, so the editor takes it over.
  int loadCount = 0;

  bool isSaving = false;

  /// Why the last action did not work, in words for the user.
  String? error;

  /// Something the user should know, for example that Jarvis changed the open note.
  String? notice;

  /// The open note as the service last sent it.
  Note? _saved;
  Map<String, dynamic> _unsaved = {};
  Timer? _saveTimer;
  Future<bool>? _saveInProgress;
  int _listRequest = 0;
  bool _disposed = false;

  NotesController(this._request, {this.saveDelay = const Duration(milliseconds: 900), this.retryDelay = const Duration(seconds: 6)});

  bool get hasUnsaved => _unsaved.isNotEmpty;

  // ---------------------------------------------------------------- list

  Future<void> refresh() async {
    final asked = ++_listRequest;
    final query = {
      'state': state.name,
      'notebook': ?notebook,
      'tag': ?tag,
      if (search.trim().isNotEmpty) 'q': search.trim(),
    };
    try {
      final answers = await Future.wait([
        _request('GET', Uri(path: 'notes', queryParameters: query).toString()),
        _request('GET', 'notes/overview'),
        if (query.length > 1 || state != NoteState.active) _request('GET', 'notes?state=active'),
      ]);
      if (asked != _listRequest || _disposed) return; // a newer search is on its way
      notes = [for (final n in answers[0]['items'] as List<dynamic>) Note.fromJson(n as Map<String, dynamic>)];
      overview = NotesOverview.fromJson(answers[1] as Map<String, dynamic>);
      final inUse = answers.length > 2 ? [for (final n in answers[2]['items'] as List<dynamic>) Note.fromJson(n as Map<String, dynamic>)] : notes;
      names = {for (final n in inUse) n.id: n.name};
      isLoaded = true;
      await _takeOverChanges();
    } catch (e) {
      debugPrint('Notes refresh failed: $e');
    }
    _notify();
  }

  /// Shows what Jarvis or another device did to the open note.
  Future<void> _takeOverChanges() async {
    final current = open;
    if (current == null || current.isDraft || hasUnsaved || isSaving) return;
    try {
      final latest = Note.fromJson(await _request('GET', 'notes/${current.id}') as Map<String, dynamic>);
      if (open?.id != latest.id || hasUnsaved || isSaving || latest.version <= (_saved?.version ?? 0)) return;
      _show(latest);
    } on HttpException catch (e) {
      if (e.message.startsWith('HTTP 404') && open?.id == current.id) _show(null);
    }
  }

  Future<void> showList({NoteState state = NoteState.active, String? notebook, String? tag}) {
    this.state = state;
    this.notebook = notebook;
    this.tag = tag;
    _notify();
    return refresh();
  }

  Future<void> find(String text) {
    search = text;
    return refresh();
  }

  // ---------------------------------------------------------------- editor

  void _show(Note? note) {
    open = _saved = note;
    _unsaved = {};
    loadCount++;
  }

  /// Opens a note after the present one is safely saved.
  Future<void> openNote(String id) async {
    if (open?.id == id || !await flush()) return _notify();
    try {
      _show(Note.fromJson(await _request('GET', 'notes/$id') as Map<String, dynamic>));
      error = notice = null;
    } catch (e) {
      error = serviceReason(e);
    }
    _notify();
  }

  Future<void> startNew({String content = ''}) async {
    if (!await flush()) return _notify();
    if (state != NoteState.active) state = NoteState.active;
    _show(Note(notebook: notebook ?? Note.defaultNotebook, tags: [?tag], updatedAt: DateTime.now()));
    error = notice = null;
    if (content.isNotEmpty) change({'content': content});
    _notify();
    unawaited(refresh());
  }

  Future<void> close() async {
    if (await flush()) _show(null);
    _notify();
  }

  /// Takes over what the user changed. Typing is saved after a short pause, everything else at once.
  void change(Map<String, dynamic> changes) {
    if (open == null) return;
    open = open!.withChanges(changes);
    _unsaved.addAll(changes);
    _saveTimer?.cancel();
    final isTyping = changes.keys.every(_textFields.contains);
    _saveTimer = Timer(isTyping ? saveDelay : Duration.zero, flush);
    _notify();
  }

  /// Saves what is not saved yet. False when that did not work; the text then stays in the editor.
  Future<bool> flush() async {
    _saveTimer?.cancel();
    while (_saveInProgress != null) {
      await _saveInProgress;
    }
    if (_unsaved.isEmpty) return true;
    final saving = _saveInProgress = _save();
    final worked = await saving;
    _saveInProgress = null;
    if (worked && _unsaved.isNotEmpty) return flush(); // typed while saving
    return worked;
  }

  Future<bool> _save() async {
    final note = open!;
    if (note.isDraft && note.isEmpty) {
      // Nothing worth keeping yet. The notebook, colour and tags stay in [open], and the first words save them too.
      _unsaved = {};
      return true;
    }
    final changes = _unsaved;
    _unsaved = {};
    isSaving = true;
    _notify();
    try {
      final answer = note.isDraft ? await _request('POST', 'notes', body: _allOf(note)) : await _patch(note.id, changes);
      _saved = Note.fromJson(answer as Map<String, dynamic>);
      // The user may have typed on meanwhile, so the text on the screen stays.
      open = _saved!.withChanges({'title': open!.title, 'content': open!.content, ..._unsaved});
      error = null;
      return true;
    } catch (e) {
      _unsaved = {...changes, ..._unsaved};
      error = serviceReason(e);
      if (!_disposed) _saveTimer = Timer(retryDelay, flush);
      return false;
    } finally {
      isSaving = false;
      if (error == null) unawaited(refresh());
      _notify();
    }
  }

  static Map<String, dynamic> _allOf(Note note) => {
        'title': note.title,
        'content': note.content,
        'notebook': note.notebook,
        'tags': note.tags,
        'color': note.color.name,
        'pinned': note.pinned,
        'private': note.isPrivate,
      };

  Future<dynamic> _patch(String id, Map<String, dynamic> changes) async {
    try {
      return await _request('PATCH', 'notes/$id', body: {...changes, 'base_version': _saved!.version});
    } on HttpException catch (e) {
      if (!e.message.startsWith('HTTP 409')) rethrow;
    }
    // Somebody else changed the note. Both texts are kept: together when they fit, else the other one in the history.
    final theirs = Note.fromJson(await _request('GET', 'notes/$id') as Map<String, dynamic>);
    final mine = changes['content'] as String?;
    final merged = mine == null ? null : mergeTexts(_saved!.content, mine, theirs.content);
    final answer = await _request('PATCH', 'notes/$id', body: {...changes, 'content': ?merged, 'base_version': theirs.version});
    final bothKept = mine == null || merged != mine || theirs.content == _saved!.content;
    notice = bothKept ? null : 'This note was also changed elsewhere. That version is in the history.';
    if (!_unsaved.containsKey('content') && (merged ?? theirs.content) != open!.content) {
      open = open!.withChanges({'content': merged ?? theirs.content});
      loadCount++;
    }
    return answer;
  }

  // ---------------------------------------------------------------- actions on one note

  Future<bool> _act(String method, String path) async {
    try {
      await _request(method, 'notes/$path');
      error = null;
    } catch (e) {
      error = serviceReason(e);
    }
    await refresh();
    return error == null;
  }

  Future<bool> _leaveAndAct(String id, String method, String path) async {
    if (open?.id == id) {
      if (!await flush()) return false;
      _show(null);
    }
    return _act(method, path);
  }

  Future<bool> archive(String id) => _leaveAndAct(id, 'POST', '$id/archive');
  Future<bool> delete(String id) => _leaveAndAct(id, 'DELETE', id);
  Future<bool> restore(String id) => _leaveAndAct(id, 'POST', '$id/restore');

  /// Deletes a note in the trash for good.
  Future<bool> purge(String id) => _leaveAndAct(id, 'POST', '$id/purge');

  Future<List<NoteRevision>> history(String id) async {
    if (!await flush()) return const [];
    final answer = await _request('GET', 'notes/$id/revisions');
    return [for (final r in answer['items'] as List<dynamic>) NoteRevision.fromJson(r as Map<String, dynamic>)];
  }

  Future<bool> goBack(String id, int version) async => await flush() && await _act('POST', '$id/undo?version=$version');

  Future<bool> renameNotebook(String name, String newName) async {
    try {
      await _request('POST', 'notes/notebooks/rename', body: {'name': name, 'new_name': newName});
      error = null;
      if (notebook == name) notebook = newName;
    } catch (e) {
      error = serviceReason(e);
    }
    await refresh();
    return error == null;
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(flush()); // closing the page must not lose the last words
    super.dispose();
  }
}

/// Joins two changes of the same text when one of them only added something at the end. Otherwise mine is kept.
String mergeTexts(String before, String mine, String theirs) {
  if (mine == before) return theirs;
  if (theirs == before) return mine;
  final common = before.trimRight();
  return theirs.startsWith(common) ? mine.trimRight() + theirs.substring(common.length) : mine;
}
