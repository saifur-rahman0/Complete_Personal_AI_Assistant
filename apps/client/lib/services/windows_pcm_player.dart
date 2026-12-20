import 'dart:async';
import 'dart:ffi';
import 'dart:io';

import 'package:ffi/ffi.dart';
import 'package:flutter/foundation.dart';

const int _waveMapper = 0xFFFFFFFF;
const int _waveFormatPcm = 1;
const int _whdrDone = 0x00000001;
const int _mmsyserrNoError = 0;

final class _WaveFormatEx extends Struct {
  @Uint16()
  external int wFormatTag;

  @Uint16()
  external int nChannels;

  @Uint32()
  external int nSamplesPerSec;

  @Uint32()
  external int nAvgBytesPerSec;

  @Uint16()
  external int nBlockAlign;

  @Uint16()
  external int wBitsPerSample;

  @Uint16()
  external int cbSize;
}

final class _WaveHdr extends Struct {
  external Pointer<Uint8> lpData;

  @Uint32()
  external int dwBufferLength;

  @Uint32()
  external int dwBytesRecorded;

  @IntPtr()
  external int dwUser;

  @Uint32()
  external int dwFlags;

  @Uint32()
  external int dwLoops;

  external Pointer<_WaveHdr> lpNext;

  @IntPtr()
  external int reserved;
}

typedef _WaveOutOpenNative = Uint32 Function(
  Pointer<IntPtr> phwo,
  Uint32 uDeviceID,
  Pointer<_WaveFormatEx> pwfx,
  IntPtr dwCallback,
  IntPtr dwInstance,
  Uint32 fdwOpen,
);
typedef _WaveOutOpenDart = int Function(
  Pointer<IntPtr> phwo,
  int uDeviceID,
  Pointer<_WaveFormatEx> pwfx,
  int dwCallback,
  int dwInstance,
  int fdwOpen,
);

typedef _WaveOutHdrNative = Uint32 Function(IntPtr hwo, Pointer<_WaveHdr> pwh, Uint32 cbwh);
typedef _WaveOutHdrDart = int Function(int hwo, Pointer<_WaveHdr> pwh, int cbwh);

typedef _WaveOutHandleNative = Uint32 Function(IntPtr hwo);
typedef _WaveOutHandleDart = int Function(int hwo);

typedef _WaveOutSetVolumeNative = Uint32 Function(IntPtr hwo, Uint32 dwVolume);
typedef _WaveOutSetVolumeDart = int Function(int hwo, int dwVolume);

class _PooledWaveBuffer {
  final Pointer<_WaveHdr> hdr;
  Pointer<Uint8> data;
  int capacity;
  bool inUse = false;

  _PooledWaveBuffer({
    required this.hdr,
    required this.data,
    required this.capacity,
  });
}

/// Zero-gap Windows PCM audio sink backed by `winmm.dll` (`waveOut`).
///
/// Queues consecutive 24 kHz 16-bit mono PCM buffers directly into the Windows
/// kernel mixer FIFO using a small pre-allocated reusable buffer pool to avoid
/// per-chunk native allocation jitter on the Dart UI thread.
class WindowsPcmPlayer {
  static const int _initialPoolSize = 10;
  static const int _defaultSlotBytes = 32768;

  final int sampleRate;
  final int channels;
  final int bitsPerSample;
  final bool enabled;

  VoidCallback? onTurnDrained;

  DynamicLibrary? _winmm;
  _WaveOutOpenDart? _waveOutOpen;
  _WaveOutHdrDart? _waveOutPrepareHeader;
  _WaveOutHdrDart? _waveOutWrite;
  _WaveOutHdrDart? _waveOutUnprepareHeader;
  _WaveOutHandleDart? _waveOutReset;
  _WaveOutHandleDart? _waveOutPause;
  _WaveOutHandleDart? _waveOutRestart;
  _WaveOutHandleDart? _waveOutClose;
  _WaveOutSetVolumeDart? _waveOutSetVolume;

  int _hWaveOut = 0;
  bool _openFailed = false;
  bool _isPaused = false;
  bool _turnCompleteSignaled = false;
  double _volume = 1.0;
  Timer? _reapTimer;
  final List<_PooledWaveBuffer> _pool = [];
  final List<_PooledWaveBuffer> _pending = [];
  int _nextPoolIdx = 0;

  WindowsPcmPlayer({
    this.sampleRate = 24000,
    this.channels = 1,
    this.bitsPerSample = 16,
    this.enabled = true,
  });

  bool get isSupported => enabled && Platform.isWindows && !_openFailed;
  bool get hasPendingAudio => _pending.isNotEmpty;

  bool _bindWinmm() {
    if (_winmm != null) return true;
    if (!enabled || !Platform.isWindows) return false;
    try {
      final lib = DynamicLibrary.open('winmm.dll');
      _waveOutOpen = lib.lookupFunction<_WaveOutOpenNative, _WaveOutOpenDart>('waveOutOpen');
      _waveOutPrepareHeader =
          lib.lookupFunction<_WaveOutHdrNative, _WaveOutHdrDart>('waveOutPrepareHeader');
      _waveOutWrite = lib.lookupFunction<_WaveOutHdrNative, _WaveOutHdrDart>('waveOutWrite');
      _waveOutUnprepareHeader =
          lib.lookupFunction<_WaveOutHdrNative, _WaveOutHdrDart>('waveOutUnprepareHeader');
      _waveOutReset = lib.lookupFunction<_WaveOutHandleNative, _WaveOutHandleDart>('waveOutReset');
      _waveOutPause = lib.lookupFunction<_WaveOutHandleNative, _WaveOutHandleDart>('waveOutPause');
      _waveOutRestart =
          lib.lookupFunction<_WaveOutHandleNative, _WaveOutHandleDart>('waveOutRestart');
      _waveOutClose = lib.lookupFunction<_WaveOutHandleNative, _WaveOutHandleDart>('waveOutClose');
      _waveOutSetVolume =
          lib.lookupFunction<_WaveOutSetVolumeNative, _WaveOutSetVolumeDart>('waveOutSetVolume');
      _winmm = lib;
      return true;
    } catch (_) {
      _openFailed = true;
      return false;
    }
  }

  /// Opens the Windows PCM output device if not already open.
  bool ensureOpen() {
    if (!isSupported) return false;
    if (_hWaveOut != 0) return true;
    if (!_bindWinmm()) return false;

    final phwo = calloc<IntPtr>();
    final fmt = calloc<_WaveFormatEx>();
    try {
      final blockAlign = channels * (bitsPerSample ~/ 8);
      fmt.ref
        ..wFormatTag = _waveFormatPcm
        ..nChannels = channels
        ..nSamplesPerSec = sampleRate
        ..nAvgBytesPerSec = sampleRate * blockAlign
        ..nBlockAlign = blockAlign
        ..wBitsPerSample = bitsPerSample
        ..cbSize = 0;

      final res = _waveOutOpen!(phwo, _waveMapper, fmt, 0, 0, 0);
      if (res != _mmsyserrNoError || phwo.value == 0) {
        _openFailed = true;
        return false;
      }
      _hWaveOut = phwo.value;
      _ensurePoolAllocated();
      setVolume(_volume);
      return true;
    } finally {
      calloc.free(phwo);
      calloc.free(fmt);
    }
  }

  void _ensurePoolAllocated() {
    if (_pool.isNotEmpty) return;
    for (int i = 0; i < _initialPoolSize; i++) {
      _pool.add(
        _PooledWaveBuffer(
          hdr: calloc<_WaveHdr>(),
          data: calloc<Uint8>(_defaultSlotBytes),
          capacity: _defaultSlotBytes,
        ),
      );
    }
  }

  _PooledWaveBuffer _acquireSlot(int neededBytes) {
    _ensurePoolAllocated();
    final len = _pool.length;
    for (int i = 0; i < len; i++) {
      final idx = (_nextPoolIdx + i) % len;
      final slot = _pool[idx];
      if (!slot.inUse) {
        _nextPoolIdx = (idx + 1) % len;
        if (slot.capacity < neededBytes) {
          calloc.free(slot.data);
          slot.data = calloc<Uint8>(neededBytes);
          slot.capacity = neededBytes;
        }
        slot.inUse = true;
        return slot;
      }
    }

    // All pool slots are currently queued in winmm; grow pool with one reusable slot.
    final cap = neededBytes > _defaultSlotBytes ? neededBytes : _defaultSlotBytes;
    final extra = _PooledWaveBuffer(
      hdr: calloc<_WaveHdr>(),
      data: calloc<Uint8>(cap),
      capacity: cap,
    )..inUse = true;
    _pool.add(extra);
    return extra;
  }

  /// Enqueues raw little-endian PCM bytes into the continuous output FIFO.
  bool enqueuePcm(Uint8List pcmBytes) {
    final evenLen = pcmBytes.length & ~1;
    if (evenLen <= 0) return true;
    if (!ensureOpen()) return false;

    _turnCompleteSignaled = false;
    _reapDoneBuffers();

    final slot = _acquireSlot(evenLen);
    slot.data.asTypedList(evenLen).setAll(
          0,
          evenLen == pcmBytes.length ? pcmBytes : Uint8List.sublistView(pcmBytes, 0, evenLen),
        );

    final hdrPtr = slot.hdr;
    hdrPtr.ref
      ..lpData = slot.data
      ..dwBufferLength = evenLen
      ..dwBytesRecorded = 0
      ..dwUser = 0
      ..dwFlags = 0
      ..dwLoops = 0
      ..lpNext = nullptr
      ..reserved = 0;

    final hdrSize = sizeOf<_WaveHdr>();
    if (_waveOutPrepareHeader!(_hWaveOut, hdrPtr, hdrSize) != _mmsyserrNoError) {
      slot.inUse = false;
      return false;
    }

    if (_waveOutWrite!(_hWaveOut, hdrPtr, hdrSize) != _mmsyserrNoError) {
      _waveOutUnprepareHeader!(_hWaveOut, hdrPtr, hdrSize);
      slot.inUse = false;
      return false;
    }

    _pending.add(slot);
    _ensureReapTimer();
    return true;
  }

  /// Marks the current spoken turn as having no more incoming audio chunks.
  void markTurnComplete() {
    _turnCompleteSignaled = true;
    _reapDoneBuffers();
    if (_pending.isEmpty) {
      _turnCompleteSignaled = false;
      _reapTimer?.cancel();
      _reapTimer = null;
      onTurnDrained?.call();
    } else {
      _ensureReapTimer();
    }
  }

  void setVolume(double volume) {
    _volume = volume.clamp(0.0, 1.0);
    if (_hWaveOut == 0 || _waveOutSetVolume == null) return;
    final channelVol = (_volume * 0xFFFF).round().clamp(0, 0xFFFF);
    final packed = (channelVol << 16) | channelVol;
    _waveOutSetVolume!(_hWaveOut, packed);
  }

  void pause() {
    if (_hWaveOut == 0 || _isPaused || _waveOutPause == null) return;
    if (_waveOutPause!(_hWaveOut) == _mmsyserrNoError) {
      _isPaused = true;
    }
  }

  void resume() {
    if (_hWaveOut == 0 || !_isPaused || _waveOutRestart == null) return;
    if (_waveOutRestart!(_hWaveOut) == _mmsyserrNoError) {
      _isPaused = false;
    }
  }

  /// Immediately halts playback and releases all queued PCM buffers (<5ms).
  void stop() {
    _turnCompleteSignaled = false;
    _isPaused = false;
    _reapTimer?.cancel();
    _reapTimer = null;

    if (_hWaveOut != 0 && _waveOutReset != null) {
      _waveOutReset!(_hWaveOut);
    }
    _freeAllPending();
  }

  void dispose() {
    stop();
    if (_hWaveOut != 0 && _waveOutClose != null) {
      _waveOutClose!(_hWaveOut);
      _hWaveOut = 0;
    }
    _freePool();
  }

  void _ensureReapTimer() {
    _reapTimer ??= Timer.periodic(
      const Duration(milliseconds: 45),
      (_) => _reapDoneBuffers(),
    );
  }

  void _reapDoneBuffers() {
    if (_hWaveOut == 0 || _pending.isEmpty) {
      if (_turnCompleteSignaled && _pending.isEmpty) {
        _turnCompleteSignaled = false;
        _reapTimer?.cancel();
        _reapTimer = null;
        onTurnDrained?.call();
      }
      return;
    }

    final hdrSize = sizeOf<_WaveHdr>();
    _pending.removeWhere((buf) {
      if ((buf.hdr.ref.dwFlags & _whdrDone) == 0) {
        return false;
      }
      _waveOutUnprepareHeader?.call(_hWaveOut, buf.hdr, hdrSize);
      buf.inUse = false;
      return true;
    });

    if (_pending.isEmpty && _turnCompleteSignaled) {
      _turnCompleteSignaled = false;
      _reapTimer?.cancel();
      _reapTimer = null;
      onTurnDrained?.call();
    } else if (_pending.isEmpty) {
      _reapTimer?.cancel();
      _reapTimer = null;
    }
  }

  void _freeAllPending() {
    final hdrSize = sizeOf<_WaveHdr>();
    for (final buf in _pending) {
      if (_hWaveOut != 0) {
        _waveOutUnprepareHeader?.call(_hWaveOut, buf.hdr, hdrSize);
      }
      buf.inUse = false;
    }
    _pending.clear();
  }

  void _freePool() {
    for (final buf in _pool) {
      calloc.free(buf.data);
      calloc.free(buf.hdr);
    }
    _pool.clear();
    _nextPoolIdx = 0;
  }
}
